# Largest upload accepted, in bytes. A 10-minute WAV (44.1 kHz, 16-bit stereo)
# is about 100 MB.
MAX_UPLOAD_BYTES = 200 * 1024 * 1024

# Listening files made from every upload (see tracks/audio.py).
MP3_BITRATE = '128k'

# Preview clips: see preview_window() in tracks/audio.py for how these combine.
# An average song is 3 to 3.5 minutes, so 30 seconds is about 15% of one. Using
# 15% as the starting point keeps previews in proportion to the track.
PREVIEW_FRACTION = 0.15
# Never longer than 30 seconds: what the spec calls a preview.
PREVIEW_MAX_SECONDS = 30
# At least 10 seconds where the track allows it: roughly 4 to 5 bars at typical
# tempos, enough to hear the groove and the sound. Anything shorter doesn't
# help a listener decide.
PREVIEW_MIN_SECONDS = 10
# Never more than half the track: past that, a preview gives the track away.
# This is what makes very short tracks (under 20 s) get less than 10 seconds.
PREVIEW_MAX_SHARE_OF_TRACK = 0.5
# Start 15% of the way in rather than at 0:00, to skip intros, count-ins and
# silence and land somewhere more representative of the track.
PREVIEW_START_FRACTION = 0.15
