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

### Share links
 - Links are signed tokens (`/listen/<token>/`) naming the track and the file. They can't be guessed or edited, need no login, and the owner's tier is re-checked on every play, so downgrading turns off premium links straight away.
 - A user can't reset their links. Once shared, a link works until their tier changes. The simplest fix is a `link_version` counter on the track, included in the token, and bumped by a "reset links" button, so every old link fails at once.
 - In the future, a user might want 30 different links to the same file, and stats on how many plays each one got, to see who or what is leaky. That means one database row per link (owner's label, play count, revoked flag) and a lookup on every play, instead of the stateless signed tokens used now.
 - The links are far too long. We could redirect to them from something shorter:
   - a text slug the user picks, or
   - one we generate, like `domain.com/username/<16 random characters>`.
   - Ideally the short code is random and stored in the database, not worked out from the track's ID (e.g. the first 16 characters of a SHA-256 of it): the ID is readable inside today's tokens, so anyone could work out the short link from it.
   - The redirect should be a 302, not a 301: browsers cache 301s permanently, so a reset or revoked link would keep redirecting from people's caches.
 - Expiring links (Enterprise) aren't built yet. Two ways I'd consider:
   - Let the storage do it. S3, and the CDNs in front of it, support time-limited signed URLs, so we'd check access, sign an S3 URL with the chosen expiry, and hand that out. S3 enforces the expiry, and the audio never passes through our servers.
   - Do it ourselves: a short custom URL backed by a database row with an expiry time. Each play looks it up: within the time limit, serve the file; otherwise record the failure somewhere (useful for the leak stats above) and show a "this link has expired" page.
   - I'm not sure how cryptographic we need to get. A signed URL with a timestamp (Django's `TimestampSigner`, or S3's own) needs no database at all, but can't be revoked early. The database version can be revoked, counted and logged, at the cost of a lookup per play.

### How to run it

A full walkthrough on macOS, from a fresh clone to uploading a track and playing its links. Linux is the same apart from installing the tools (`apt install python3.13 python3.13-venv ffmpeg`); Windows is untested.

**1. Install the tools** (needs [Homebrew](https://brew.sh)):

```bash
brew install git python@3.13 ffmpeg
```

ffmpeg converts uploads into the 128 kbps MP3 preview and stream files. The app and the tests both need it.

**2. Get the code:**

```bash
git clone git@github.com:ElliottLandsborough/discovery.git
cd discovery
```

**3. Install the Python packages** into a virtual environment (`.venv`, inside the project):

```bash
make install
source .venv/bin/activate
```

The second line makes `python` mean the project's Python for the rest of this terminal session. Your prompt shows `(.venv)` while it's active.

**4. Create the database and an admin user:**

```bash
python manage.py migrate
python manage.py createsuperuser
```

`createsuperuser` asks for a username, email (can be blank) and password. Every new user starts on the **Basic** tier.

**5. Check everything works** (optional, about 10 seconds):

```bash
python manage.py test
make lint
```

**6. Start the server**, and leave it running in this terminal:

```bash
python manage.py runserver
```

**7. Upload a track.** In a **second** terminal window:

```bash
cd discovery
make upload
```

A file picker opens: choose any MP3 or WAV (there are two in `assets/audio/`). To skip the picker:

```bash
make upload FILE=assets/audio/davihugo-think-break-with-amen-break-amen-think-break-457749.mp3
```

It uploads the file as your admin user, through the real API, and prints the track's share links:

```
Uploaded "davihugo-think-break-..." (mp3, 366,352 bytes), id 5eae259c-....
Share links (Basic tier):
  preview   http://127.0.0.1:8000/listen/eyJ0cmFjayI6...:1xblgk:lYhl.../
```

**8. Play the links.** They work for anyone, without logging in:

- The quickest way: open http://127.0.0.1:8000/debug/tracks/, a development-only page listing every track on the system with a player for each link. It's deliberately insecure, says so on the page, and only works while `DEBUG` is on.
- Paste one into **Chrome or Firefox** to play it. (Safari may not: it expects audio servers to support "range requests", which Django's development server doesn't.)
- Or download and play it from the terminal with macOS's built-in player:
  ```bash
  curl -o preview.mp3 'http://127.0.0.1:8000/listen/<paste the token>/'
  afplay preview.mp3
  ```

**9. See your track list, with links,** in the browser:

1. Log in at http://127.0.0.1:8000/api-auth/login/ with the admin user.
2. Go to http://127.0.0.1:8000/api/tracks/. Each track shows its duration, format, status and `links`.

Or from the terminal: `curl -u <username>:<password> http://127.0.0.1:8000/api/tracks/`

**10. Try the other tiers.** Basic only gets the preview. To get the stream and original links too:

1. Open http://127.0.0.1:8000/admin/, then Users, then your user.
2. Change **Tier** to Premium (or Enterprise) at the bottom, and save.
3. Reload http://127.0.0.1:8000/api/tracks/: every track now has `preview`, `stream` and `original` links. No re-upload needed.

Set it back to Basic and the stream and original links stop working, even ones already shared.

### Key decisions and trade-offs

`Please see the notes section`

### What you'd do next with more time

### AI tools

Claude with VSCode extension.
