# Music File Hosting API

A Django REST Framework API for musicians to upload tracks and get back links to them.

## How to run it

A full walkthrough on macOS, from a fresh clone to uploading a track and playing its links. Linux is the same apart from installing the tools (`apt install python3.13 python3.13-venv ffmpeg`); Windows is untested.

**Starting over?** If you already have a copy set up and want to reset it to a fresh clone, run this in the project folder, then carry on from step 3:

```bash
make clean
```

It deletes the local database (every user and track), all uploaded and processed audio in `media/`, the virtual environment, and Python and Ruff caches. Your code, `.env` and personal notes aren't touched. It lists what it's about to delete and where, and asks you to confirm first. It only ever works on this project's folder, wherever you run it from. Stop `runserver` first.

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
Uploaded "davihugo-think-break-..." (mp3, 366,352 bytes), uuid 5eae259c-....
Share links (Basic tier):
  preview   http://127.0.0.1:8000/listen/eyJ0cmFjayI6...:GvOcIVNh.../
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

## Progress

### What was done

- **Upload** a track (MP3 or WAV) with `POST /api/tracks/`, logged in. The format is checked from the file's contents, not its name, with a 200 MB size limit. A SHA-256 checksum of the original is saved.
- **List** your tracks with `GET /api/tracks/`: only your own, newest first, 50 per page, with duration, format, status and links.
- **Processing** with ffmpeg: the duration is read, then a preview clip and a full-length stream are made, both 128 kbps MP3s.
- **Tiers:** every user has a tier (Basic by default, changed in the admin). Basic gets a preview link; Premium and Enterprise also get stream and original links. Links work without logging in, and the tier is checked again on every play.
- **Extras:** GitHub Actions runs `make lint` and `make test` on every push and pull request. `make install`, `make test`, `make lint`, `make format`, `make upload`, `make clean`, and a development-only page listing every track at `/debug/tracks/`.
- **Tests:** 45, run with `python manage.py test`.

### What still needs to be done

- **Expiring links (Enterprise, 300 to 30000 seconds):** not built. How I'd do it is under *What you'd do next with more time*.
- Everything else I'd improve is listed there too.

## Key decisions and trade-offs

_Gaps in the commit history coincide with local environment setup._

### The big assumption: who are the links for?
 - The brief says what links each tier "gets", but never says who opens them. I've assumed the tier is the uploader's plan, and the links are for sharing: anyone the musician sends one to can play it, no account needed. The listener's tier doesn't matter.
 - Why: the Enterprise expiring link only makes sense if links are for other people. If links only worked for the owner while logged in, an expiring one would be pointless.
 - So a Basic musician can only share a preview. Premium can share the full 128 kbps stream and the original. The track list itself still needs a login.

### Black Sabbath - No More `Tiers`
 - Why would a user's account tier be in a Profile model, why not in, for example, their subscription model? Maybe their subscription has more than one row? Why not just a new column in the user model? I don't know the Django way, and I also don't know how these users will be allocated their tiers?
 - When a user joins do their default to 'basic tier' or 'no tier'? Do they join first, pay after, or pay and join at the same time? At what point does their card get denied/accepted?
 - Do we want to cascade deletes? Is the 1-1 relationship actually mapped in your database engine? Discussion point - why not just define an int? Is this database huge?
 - What I went with for now:
   - A `Profile` model, one-to-one with Django's built-in `User`, with a single `tier` field. Adding a column to the user itself means a custom user model, which Django wants set up before the very first migration. In a real project I'd start with a custom user model.
   - Everyone defaults to Basic. A signal creates the profile whenever a user is created, and a migration backfilled users that already existed. The tier section is hidden on the admin's "Add user" page, otherwise the admin tries to create a second profile and crashes.
   - Yes, deletes cascade: deleting a user deletes their profile and their tracks. Yes, the one-to-one is real in the database: a foreign key plus a unique constraint. A plain int would lose both of those, plus the index and the ORM joins, for no saving at all.
   - I didn't index `tier`: three possible values, so an index barely helps.

### Famous song with `Tracks` in the title
- Naively, my tracks can only have one owner. Can a track have multiple owners? Or maybe the owner is more like the 'uploader' and then you can have a separate table called... viewers? Which maps track_id to user_id as someone who is allowed to 'see' the track?
- For example, on google docs, I define two types of share. An 'anyone with the url' share and then also an email address, and then I think a silent third is a google/gmail email address, who gets even more features and becomes a taggable collaborator instead of an anonymous viewer/editor. This example has three different user tiers behind the scenes.
- Slug validation/generation is a whole can of worms I'm not sure I have time to implement today.
- What I went with for now:
  - Tracks have a plain integer `id` (1, 2, 3...) as the primary key, and every relationship uses it. It's what developers see in the admin, the logs and the database, so when something goes wrong it's "track 42", not a 36-character string.
  - Each track also has a random `uuid`, and that's the only identifier that leaves the server: API responses, share-link tokens and file paths. So nobody outside can count tracks or guess the next one. The integer id is never exposed, and a test checks that.
  - Slugs are optional and unique per owner, not across the whole site: two producers can both have an `intro`. A missing slug is stored as NULL rather than "" so one owner can have many slugless tracks (that's why there's a `noqa: DJ001` on it).
  - An `(owner, -created_at)` index, because every list is "my tracks, newest first".

### File uploads
 - I have jumped straight to file uploads - if i can define some tests for this and then write the upload endpoint, this will be quite a good user journey/endpoint to have multiple cases being validated.
 - I wasted some time writing some id tags to the files, of course I have no code to parse them. I'm not sure if this is even a requirement, but it might be useful to store somewhere.
 - The file size limit defined in python is a last line of defence. We may want to define this closer to the user in an nginx config or whatever load balancer we have.
 - Are file uploads async? I'm not sure about django here - do we accept uploads like this? Do we send the uploads straight to cloud or to a CDN? This is another massive issue I'm not sure I have time for here.
 - What if the file is huge? Do we accept videos?
 - What if the file is huge, or the internet is slow? Do we show upload progress?
 - What I went with for now:
   - The format is worked out from the first bytes of the file (`RIFF....WAVE` for WAV, an ID3 tag or MPEG frame for MP3), never from the name or content type, which the client controls. A text file renamed to `.mp3` is rejected. It only reads 12 bytes though, so a file that starts right and is corrupt later gets through to processing.
   - 200 MB limit (a 10-minute WAV is about 100 MB).
   - The SHA-256 of the original is saved at upload, while we know the file is exactly what the user sent. Later, re-hashing the stored file shows if it's been corrupted or tampered with. SHA-256 over CRC because CRC can be faked on purpose, and hashing speed doesn't matter next to reading the file from disk.
   - Every file for a track lives in one folder: `tracks/<owner id>/<track uuid>/original.*`, `preview.mp3`, `stream.mp3`. The names are chosen by the server; the user's filename is only kept for display.
   - Files are never served straight from the media folder. Every download goes through the app, which checks access first. On disk they're `0640` (folders `0750`), so other accounts on the server can't read them; Django's default would be readable by everyone.
   - The owner is always whoever is logged in, never a value from the request.

### Processing a track
 - When a track is uploaded, the file, format, size and sha256 checksum are saved first
 - Processing then saves the length, read from the file with mutagen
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
 - More of what I went with:
   - Processing runs inside the upload request for now, so the upload response already says `ready`. `process_track()` takes a track ID rather than a track, so it can be handed to a background worker later without changing it. Statuses are `pending`, `ready` and `failed`.
   - Every upload gets a preview and a stream, whatever the uploader's tier. Tiers only decide which links are handed out, so upgrading works straight away for old tracks, with no reprocessing.
   - ffmpeg is called directly rather than through pydub: it streams the file instead of loading it all into memory, and it's two fewer dependencies. Settings: `libmp3lame` at `128k` (constant bitrate), `-vn` to drop embedded cover art, `-ss` before `-i` so the preview seeks straight to its start.
   - The original is copied out of storage into a temp folder before ffmpeg runs, so the same code works if files move to S3.
   - MP3 uploads are re-encoded too: the test MP3 is 256 kbps, and the brief wants 128.
   - ffmpeg is now needed to run the app and the tests.

### Share links
 - Links are signed tokens (`/listen/<token>/`) naming the track and the file. They can't be guessed or edited, need no login, and the owner's tier is re-checked on every play, so downgrading turns off premium links straight away.
 - A user can't reset their links. Once shared, a link works until their tier changes.
 - There is exactly one link per file per track: one preview link, one stream link and one original link. This project has absolutely no ability for a user to have more than one link per song.
 - Tiers stack, so a higher tier user can already share what a lower tier gets: a Premium user can send someone just the preview link. What they can't do is create a separate link of a lower tier, e.g. a new preview-only link for one person, with its own expiry or stats.
 - What I went with for now:
   - The token is signed with Django's `Signer`, without a timestamp, so the same file always gets the same link. (The first version used `signing.dumps()`, which adds the time, and the link changed on every page refresh.)
   - The token is signed, not encrypted: anyone can read the track's UUID and file kind inside it, they just can't change them.
   - Every refusal is a 404 (bad token, tier doesn't allow it, track deleted), so a stranger can't tell what exists.
   - A preview link can't be edited into a stream link, because the file kind is inside the signature. Even a validly signed stream link for a Basic track is refused, because the tier is checked when it's played.

### Other decisions
 - Pagination, 50 tracks a page, so a big library isn't one huge query and response.
 - Listing takes 3 queries however many tracks there are (count, page, your tier), and a test checks it so an N+1 can't creep in.
 - Tests first for the upload endpoint (they failed until the endpoint existed). Tests create tracks straight in the database when they're about lists or links, so they don't depend on uploads or ffmpeg. The long-track test generates a 4-minute tone with ffmpeg, because my real samples are short.
 - `/debug/tracks/` is a cheat page listing every track with a player. It's deliberately insecure, says so on the page, only works while `DEBUG` is on, and escapes everything so a track title can't inject HTML.
 - `make upload` is a Django management command that posts through the real API in-process as the first superuser. No password needed, so it refuses to run unless `DEBUG` is on.
 - Ruff for linting and formatting (`make lint`, `make format`), kept in `requirements-dev.txt` because production doesn't need it.
 - Python 3.13, because Django 6.1 supports 3.12 to 3.14 (my default `python3` was 3.15).
 - I rewrote the git history once to tidy the README, which stripped the commit signatures, so I re-signed them all with the original dates. That's why GitHub shows every commit verified at the same time.

## What you'd do next with more time

 - **Expiring links (Enterprise).** Two ways I'd consider:
   - Let the storage do it. S3, and the CDNs in front of it, support time-limited signed URLs, so we'd check access, sign an S3 URL with the chosen expiry, and hand that out. S3 enforces the expiry, and the audio never passes through our servers.
   - Do it ourselves: a short custom URL backed by a database row with an expiry time. Each play looks it up: within the time limit, serve the file; otherwise record the failure somewhere (useful for the leak stats below) and show a "this link has expired" page.
   - I'm not sure how cryptographic we need to get. A signed URL with a timestamp (Django's `TimestampSigner`, or S3's own) needs no database at all, but can't be revoked early. The database version can be revoked, counted and logged, at the cost of a lookup per play.
 - **Resetting links.** The simplest fix is a `link_version` counter on the track, included in the token, and bumped by a "reset links" button, so every old link fails at once.
 - **More than one link per song.** A user of a higher tier should be able to create links of the tier below them if they want, e.g. an Enterprise user making a preview-only link for a blog and a full-stream link for a label. That means links become their own thing, not just worked out from the track.
 - **Per-link stats.** In the future, a user might want 30 different links to the same file, and stats on how many plays each one got, to see who or what is leaky. That means one database row per link (owner's label, play count, revoked flag) and a lookup on every play, instead of the stateless signed tokens used now.
 - **Shorter links.** The links are far too long. We could redirect to them from something shorter:
   - a text slug the user picks, or
   - one we generate, like `domain.com/username/<16 random characters>`.
   - Ideally the short code is random and stored in the database, not worked out from the track's UUID (e.g. the first 16 characters of a SHA-256 of it): the UUID is readable inside today's tokens, so anyone could work out the short link from it.
   - The redirect should be a 302, not a 301: browsers cache 301s permanently, so a reset or revoked link would keep redirecting from people's caches.
 - **Background processing.** Move `process_track()` to a worker (Celery, or Django's tasks framework) so big uploads don't hold the request open, and add retries for `failed` tracks.
 - **Serving files properly.** Django doesn't support range requests, so Safari may not play the links. In production nginx (`X-Accel-Redirect`) or S3 would send the bytes after the app has checked access.
 - **Storage.** Postgres instead of SQLite, and a private S3 bucket via `django-storages` (only the `STORAGES` setting changes).
 - **Upload limits closer to the user**, in nginx or the load balancer, as well as the Python one.
 - **Full validation.** Have ffmpeg decode the whole file on upload, not just check the first 12 bytes.
 - **Deleting tracks deletes the database rows but not the files on disk.** Needs cleaning up.
 - **Checksum scan.** A job that re-hashes every stored file and reports anything that doesn't match its saved SHA-256. Checksums kept in the same database as the files only help if an attacker can reach the files but not the database, so they could live somewhere separate, or use storage that can't be overwritten (S3 Object Lock or versioning).
 - **Logging and monitoring.** Processing failures are logged, but nothing collects them or alerts on them yet.

## AI tools

Claude with VSCode extension. I worked through it one step at a time, committing as I went, and pushed back where I disagreed. Things I changed or rejected:
 - Claude suggested a UUID as the track's primary key. I changed it: a plain integer id is the primary key and is used for every relationship, because it's cleaner for developers when everything goes wrong, and the UUID is its own field, only used where a track's identity leaves the server. Most producers I know wouldn't want a UUID in a URL either, they'd want a public facing slug they can define, so I added an optional slug (unique per owner).
 - Claude suggested keeping the audio processing as a stub that just copied the original file, because I was past the suggested time. I refused: the spec says 128 kbps MP3s, so I installed ffmpeg and had it convert them properly, with tests that check the bitrate and length.
 - The first preview was the first 30 seconds of the track. I changed it to be proportional (15%, starting 15% in), because 30 seconds is most of a short track. I first set the minimum to 1 second; after talking it through I went with 10 seconds and a cap of half the track.
 - Claude's first Makefile had a `make activate` target. It could only print the activate command, because make runs in its own shell and can't change mine, so I removed it.
 - I asked for a basic HTML page behind each link, then changed my mind and had the links point straight at the audio files.
