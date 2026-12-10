# Music File Hosting API

A Django REST Framework API for musicians to upload tracks and get back links to them.

## Features

- Upload a track (MP3 or WAV) over HTTP.
- List your tracks, with duration and format.
- Three account tiers:
  - **Basic:** a link to a 30-second preview clip (MP3, 128 kbps).
  - **Premium:** the preview, a full-length MP3 (128 kbps) for streaming, and a link to the original upload.
  - **Enterprise:** everything in Premium, plus links to a track that expire after a chosen number of seconds (300 to 30000).

There's no frontend: use the DRF browsable API, curl or HTTPie. Registration and login aren't part of the API; users are created in the Django admin.

## Getting started

Requires Python 3.12+.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Log in at http://127.0.0.1:8000/api-auth/login/ and you'll land on the API root at http://127.0.0.1:8000/api/. The admin is at http://127.0.0.1:8000/admin/.

Run the tests with:

```bash
python manage.py test
```

If you use pydub, you'll need ffmpeg installed (`brew install ffmpeg` or `apt install ffmpeg`). On Python 3.13+ you'll also need `pip install audioop-lts`, because pydub depends on the `audioop` module, which was removed from the standard library.

## Notes

_Gaps in the commit history coincide with local environment setup._

### Black Sabbath - No More `Tiers`
 - Why would a user's account tier be in a Profile model, why not in, for example, their subscription model? Maybe their subscription has more than one row? Why not just a new column in the user model? I don't know the Django way, and I also don't know how these users will be allocated their tiers?
 - When a user joins do their default to 'basic tier' or 'no tier'? Do they join first, pay after, or pay and join at the same time? At what point does their card get denied/accepted?
 - Do we want to cascade deletes? Is the 1-1 relationship actually mapped in your database engine? Discussion point - why not just define an int? Is this database huge?

### Famous song with `Tracks` in the title
- Naively, my tracks can only have one owner. Can a track have multiple owners? Or maybe the owner is more like the 'uploader' and then you can have a separate table called... viewers? Which maps track_id to user_id as someone who is allowed to 'see' the track?
- Slug validation/generation is a whole can of worms i'm not sure I have time to implement today.

### File uploads
 - I have jumped straight to file uploads - if i can define some tests for this and then write the upload endpoint, this will be quite a good user journey/endpoint to have multiple cases being validated.
 - I wasted some time writing some id tags to the files, of course I have no code to parse them. I'm not sure if this is even a requirement, but it might be useful to store somewhere.
 - The file size limit defined in python is a last line of defence. We may want to define this closer to the user in an nginx config or whatever load balancer we have.
 - Are file uploads async? I'm not sure about django here - do we accept uploads like this? Do we send the uploads straight to cloud or to a CDN? This is another massive issue I'm not sure I have time for here.
 - What if the file is huge? We we accept videos?
 - What if the file is huge? Do we show upload progress?
 - What if the internet is slow? Do we show upload progress?

### Processing a track
 - First track info item saved is the length
 - Get an sha256 checksum of the original
 - We convert and cut files where needed
 - My demo files aren't 30 seconds long even when combined...
 - Processing has one catch-all: if anything in it fails (reading the length, or ffmpeg converting the file), the upload is still kept, the track is marked `failed`, and the error is logged with the track's ID. One bad file shouldn't 500 the upload or break the track list.
 - There's no specific handling for ffmpeg errors yet. A valid upload is assumed to convert. Cases I expect we'd need to fix later: unusual channel counts or sample rates, very long files making the upload request slow, and ffmpeg not being installed on a server.
 - A `failed` track currently has no retry. Fixing a bug means calling `process_track(track_id)` again, which replaces the old files rather than piling up copies.
 - The brief asks for a 30-second preview. I've made it proportional instead, because 30 seconds of a 40-second track gives most of it away:
   - Length: 15% of the track (30 s is about 15% of an average 3 to 3.5 minute song), at least 10 s and at most 30 s, but never more than half the track.
   - Start: 15% of the way in, not 0:00, to skip intros, count-ins and silence.
   - Rounded to whole seconds, halves up (Python's `round()` rounds 4.5 to 4).
   - So any track of 3 min 20 s or longer gets exactly the 30 seconds the brief asks for. A 1-minute track gets 10 s, an 11-second sample gets 5 s.
   - The numbers are constants in `tracks/constants.py`, and `preview_window()` in `tracks/audio.py` is plain arithmetic, so it's tested for every length from 0.1 s to 10 minutes.

### How to run it

Requires Python 3.12+.

```bash
python3 -m venv .venv
source .venv/bin/activate
brew install ffmpeg
```

Or possibly:

```bash
apt install ffmpeg
```

And then finally:

```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

*Bonus:* Upload a track of your choice to the api, and then view it. This is untested on windows and linux. See `upload_track.py` header comments for more options.

```bash
make upload
```

### Key decisions and trade-offs

`Please see the notes section`

### What you'd do next with more time

### AI tools

Claude with VSCode extension.
