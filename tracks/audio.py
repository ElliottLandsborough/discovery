"""Audio handling, kept separate from the API so it can later run in a worker."""

import logging

import mutagen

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


def process_track(track_id):
    """Process an uploaded track and mark it ready, or failed if anything goes wrong.

    Takes an ID rather than a Track so it can become a background task (Celery,
    or Django's tasks framework) without changing its signature: a worker is
    handed an ID, not a live Python object.

    STUB: for now this only reads the duration. Still to come here: the
    30-second preview and the full-length 128 kbps MP3, e.g. with pydub + ffmpeg:
        AudioSegment.from_file(path)[:30_000].export(..., format='mp3', bitrate='128k')
    """
    track = Track.objects.get(pk=track_id)
    try:
        track.duration_seconds = read_duration(track)
        track.status = ProcessingStatus.READY
    except Exception:
        # One bad file shouldn't break the upload or the list: record the failure
        # on the track, and log the details for whoever investigates.
        logger.exception('Processing failed for track %s', track_id)
        track.status = ProcessingStatus.FAILED
    track.save(update_fields=['duration_seconds', 'status', 'updated_at'])
