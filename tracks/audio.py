"""Audio handling, kept separate from the API so it can later run in a worker."""

import logging
import math
import subprocess
import tempfile
from pathlib import Path

import mutagen
from django.core.files import File
from django.db.models.fields.files import FieldFile

from .constants import (
    MP3_BITRATE,
    PREVIEW_FRACTION,
    PREVIEW_MAX_SECONDS,
    PREVIEW_MAX_SHARE_OF_TRACK,
    PREVIEW_MIN_SECONDS,
    PREVIEW_START_FRACTION,
)
from .models import AudioFormat, ProcessingStatus, Track

logger = logging.getLogger(__name__)


def detect_format(uploaded_file: File[bytes]) -> AudioFormat | None:
    """Return the AudioFormat from the file's first bytes, or None if it isn't MP3 or WAV.

    This reads the file header only, so it rejects files that are clearly not
    audio (such as a renamed text file) but not every corrupt one. Decoding the
    whole file (for example with ffmpeg) is the full check.
    """
    uploaded_file.seek(0)
    header: bytes = uploaded_file.read(12)
    uploaded_file.seek(0)

    # WAV: a RIFF container whose type is WAVE.
    if header[0:4] == b'RIFF' and header[8:12] == b'WAVE':
        return AudioFormat.WAV
    # MP3: an ID3 tag, or straight into an MPEG audio frame (11 sync bits set).
    if header[0:3] == b'ID3':
        return AudioFormat.MP3
    if len(header) >= 2 and header[0] == 0xFF and (header[1] & 0xE0) == 0xE0:
        return AudioFormat.MP3
    return None


def read_duration(track: Track) -> float:
    """Return the track's length in seconds, read from the stored original file.

    mutagen reads MP3 and WAV headers in pure Python, with no ffmpeg needed.
    The file is opened through Django's storage, so this works unchanged if
    files move from local disk to S3.
    """
    with track.original_file.open('rb') as audio:
        # Left untyped on purpose: mutagen.File() has no type hints, and its
        # FileType class declares info as None, so typing it would be wrong.
        info = mutagen.File(audio)
    if info is None:
        raise ValueError('mutagen could not read the file as audio')
    length: float = info.info.length
    return length


def round_half_up(seconds: float) -> int:
    """Round to the nearest whole second, with halves going up (4.5 -> 5).

    Python's own round() sends halves to the nearest even number
    (round(4.5) == 4, round(5.5) == 6), which is right for statistics but
    surprising for durations.
    """
    return math.floor(seconds + 0.5)


def preview_window(duration_seconds: float) -> tuple[int, int]:
    """Return (start, length) of the preview clip, both in whole seconds.

    length: 15% of the track, rounded to a whole second, then kept between
    10 and 30 seconds, but never more than half the track (rounded down, so
    it really is no more than half). Tracks under 2 seconds still get 1 second.
    start: 15% of the way into the track, rounded the same way, then moved
    earlier if needed so the clip never runs past the end.

    Examples:
        4 min (240 s)      -> 15% is 36, cap 30         -> 0:36, 30 s
        3 min 20 s (200 s) -> 15% is exactly 30         -> 0:30, 30 s
        2 min (120 s)      -> 15% is 18                 -> 0:18, 18 s
        45 s               -> 15% is 6.75, minimum 10   -> 0:07, 10 s
        11.37 s            -> minimum 10, but half is 5.69, so 5 -> 0:02, 5 s
        2.35 s             -> half is 1.18, so 1        -> 0:00, 1 s
        0.5 s              -> 1 s from 0:00: ffmpeg stops at the end of the
                              track, so the preview is the whole half-second

    Whole seconds keep clips predictable and easy to describe ("0:07 to 0:17").
    """
    length = round_half_up(duration_seconds * PREVIEW_FRACTION)
    length = max(PREVIEW_MIN_SECONDS, min(length, PREVIEW_MAX_SECONDS))
    # Floor, not round: rounding 5.69 up to 6 would be more than half the track.
    # max(1, ...) so tracks under 2 seconds still get a 1-second preview.
    largest_share = max(1, math.floor(duration_seconds * PREVIEW_MAX_SHARE_OF_TRACK))
    length = min(length, largest_share)

    start = round_half_up(duration_seconds * PREVIEW_START_FRACTION)
    # Pull the start back so start + length fits inside the track. Rounding both
    # up can otherwise push the clip a fraction of a second past the end.
    latest_start = math.floor(duration_seconds - length)
    start = max(0, min(start, latest_start))
    return start, length


def transcode_to_mp3(
    source_path: Path, output_path: Path, start_seconds: int = 0, max_seconds: int | None = None
) -> None:
    """Encode any audio ffmpeg can read as a constant 128 kbps MP3.

    start_seconds skips that much of the beginning; max_seconds stops after that
    much audio. Leave both out for the whole track.

    Calls ffmpeg directly rather than through pydub: ffmpeg streams the file
    instead of loading it all into memory, and it saves two dependencies.

    ffmpeg errors are not recovered from here: a valid upload is assumed to
    convert. A failure raises RuntimeError carrying ffmpeg's own error message,
    so it surfaces (and is logged) rather than leaving a missing or half-written
    file. Known gaps to fix when they
    come up: uploads with more channels or a higher sample rate than MP3
    supports (ffmpeg usually adapts these itself), very long files that make
    the upload request slow, and ffmpeg not being installed at all.
    """
    command = [
        'ffmpeg',
        '-nostdin',  # never wait for keyboard input
        '-y',  # overwrite the (empty) output file
        '-loglevel', 'error',
    ]  # fmt: skip
    if start_seconds:
        # Before -i, so ffmpeg seeks in the input instead of decoding and
        # discarding everything up to the start. Exact when re-encoding.
        command += ['-ss', str(start_seconds)]
    command += [
        '-i', str(source_path),
        '-vn',  # drop embedded cover art, which MP3 uploads often carry
    ]  # fmt: skip
    if max_seconds is not None:
        command += ['-t', str(max_seconds)]  # stop after this many seconds
    command += [
        '-codec:a', 'libmp3lame',
        '-b:a', MP3_BITRATE,  # a fixed bitrate makes LAME encode CBR
        str(output_path),
    ]  # fmt: skip
    try:
        # S603: the command is a list with no shell, so a filename can't inject a
        # command; the paths are ones this code chose.
        subprocess.run(command, check=True, capture_output=True)  # noqa: S603
    except subprocess.CalledProcessError as error:
        # CalledProcessError's message is only the command and exit code: ffmpeg's
        # reason is on stderr. Keep its end (where the error is) in the exception,
        # so it reaches the 'Processing failed' log line.
        stderr: bytes = error.stderr  # bytes: the command ran without text=True
        reason = stderr.decode(errors='replace').strip()[-500:]
        raise RuntimeError(f'ffmpeg failed ({error.returncode}): {reason}') from error


def make_listening_files(track: Track) -> None:
    """Create the preview clip and the full-length stream, both 128 kbps MP3s.

    Needs track.duration_seconds to be set first, to place the preview.
    """
    if track.duration_seconds is None:
        raise ValueError('read the duration before making listening files')
    preview_start, preview_length = preview_window(track.duration_seconds)

    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        # ffmpeg needs a real file path. Copying out of storage first keeps this
        # working when files live in S3 rather than on local disk.
        source = workdir / f'original.{track.format}'
        with track.original_file.open('rb') as original, source.open('wb') as copy:
            chunk: bytes  # opened in binary mode
            for chunk in original.chunks():
                copy.write(chunk)

        outputs: list[tuple[FieldFile, str, int, int | None]] = [
            (track.preview_file, 'preview.mp3', preview_start, preview_length),
            (track.stream_file, 'stream.mp3', 0, None),
        ]
        for field, name, start_seconds, max_seconds in outputs:
            encoded = workdir / name
            transcode_to_mp3(source, encoded, start_seconds, max_seconds)
            if field:
                # Reprocessing: remove the old file first, or storage would keep it and
                # save the new one under a different, randomly suffixed name.
                field.delete(save=False)
            with encoded.open('rb') as mp3:
                field.save(name, File(mp3), save=False)


def process_track(track_id: int) -> None:
    """Process an uploaded track and mark it ready, or failed if anything goes wrong.

    Takes an ID rather than a Track so it can become a background task (Celery,
    or Django's tasks framework) without changing its signature: a worker is
    handed an ID, not a live Python object.
    """
    track = Track.objects.get(pk=track_id)
    try:
        track.duration_seconds = read_duration(track)
        make_listening_files(track)
        track.status = ProcessingStatus.READY
    except Exception:
        # One bad file shouldn't break the upload or the list: record the failure
        # on the track, and log the details for whoever investigates.
        logger.exception('Processing failed for track %s', track_id)
        track.status = ProcessingStatus.FAILED
    track.save(
        update_fields=['duration_seconds', 'preview_file', 'stream_file', 'status', 'updated_at']
    )
