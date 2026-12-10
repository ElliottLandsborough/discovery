"""Audio handling, kept separate from the API so it can later run in a worker."""

import logging
import subprocess
import tempfile
from pathlib import Path

import mutagen
from django.core.files import File

from .constants import MP3_BITRATE, PREVIEW_SECONDS
from .models import AudioFormat, ProcessingStatus, Track

logger = logging.getLogger(__name__)


def detect_format(uploaded_file):
    """Return the AudioFormat from the file's first bytes, or None if it isn't MP3 or WAV.

    This reads the file header only, so it rejects files that are clearly not
    audio (such as a renamed text file) but not every corrupt one. Decoding the
    whole file (for example with ffmpeg) is the full check.
    """
    uploaded_file.seek(0)
    header = uploaded_file.read(12)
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


def read_duration(track):
    """Return the track's length in seconds, read from the stored original file.

    mutagen reads MP3 and WAV headers in pure Python, with no ffmpeg needed.
    The file is opened through Django's storage, so this works unchanged if
    files move from local disk to S3.
    """
    with track.original_file.open('rb') as audio:
        info = mutagen.File(audio)
    if info is None:
        raise ValueError('mutagen could not read the file as audio')
    return info.info.length


def transcode_to_mp3(source_path, output_path, max_seconds=None):
    """Encode any audio ffmpeg can read as a constant 128 kbps MP3.

    Calls ffmpeg directly rather than through pydub: ffmpeg streams the file
    instead of loading it all into memory, and it saves two dependencies.

    ffmpeg errors are not handled here: a valid upload is assumed to convert.
    check=True turns a failure into a CalledProcessError, so it surfaces rather
    than leaving a missing or half-written file. Known gaps to fix when they
    come up: uploads with more channels or a higher sample rate than MP3
    supports (ffmpeg usually adapts these itself), very long files that make
    the upload request slow, and ffmpeg not being installed at all.
    """
    command = [
        'ffmpeg',
        '-nostdin',  # never wait for keyboard input
        '-y',  # overwrite the (empty) output file
        '-loglevel', 'error',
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
    subprocess.run(command, check=True, capture_output=True)


def make_listening_files(track):
    """Create the 30-second preview and the full-length stream, both 128 kbps MP3s."""
    with tempfile.TemporaryDirectory() as workdir:
        workdir = Path(workdir)
        # ffmpeg needs a real file path. Copying out of storage first keeps this
        # working when files live in S3 rather than on local disk.
        source = workdir / f'original.{track.format}'
        with track.original_file.open('rb') as original, source.open('wb') as copy:
            for chunk in original.chunks():
                copy.write(chunk)

        outputs = [
            (track.preview_file, 'preview.mp3', PREVIEW_SECONDS),
            (track.stream_file, 'stream.mp3', None),
        ]
        for field, name, max_seconds in outputs:
            encoded = workdir / name
            transcode_to_mp3(source, encoded, max_seconds=max_seconds)
            if field:
                # Reprocessing: remove the old file first, or storage would keep it and
                # save the new one under a different, randomly suffixed name.
                field.delete(save=False)
            with encoded.open('rb') as mp3:
                field.save(name, File(mp3), save=False)


def process_track(track_id):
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
