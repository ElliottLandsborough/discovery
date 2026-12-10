"""Audio handling, kept separate from the API so it can later run in a worker."""

from .models import AudioFormat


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
