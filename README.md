# Music File Hosting API

[![Tests](https://github.com/ElliottLandsborough/discovery/actions/workflows/tests.yml/badge.svg)](https://github.com/ElliottLandsborough/discovery/actions/workflows/tests.yml)
[![codecov](https://codecov.io/gh/ElliottLandsborough/discovery/graph/badge.svg?token=XPSG2ZFLJR)](https://codecov.io/gh/ElliottLandsborough/discovery)

A Django REST Framework API for musicians to upload tracks and get back links to them.

## How to run it

A full walkthrough on macOS, from a fresh clone to uploading a track and playing its links. Linux is the same apart from installing the tools (`apt install python3.13 python3.13-venv ffmpeg`); Windows is untested.

**Starting over?** If you already have a copy and want to reset it to a fresh clone, run this in the project folder, then carry on from step 3:

```bash
make clean
```

It deletes the local database (every user and track), uploaded and processed audio in `media/`, the virtual environment, and Python and Ruff caches. Your code, `.env` and personal notes aren't touched. It lists what it's about to delete and asks you to confirm first. It only ever works on this project's folder, wherever you run it from. Stop `runserver` first.

**1. Install the tools** (needs [Homebrew](https://brew.sh)):

```bash
brew install git python@3.13 ffmpeg
```

ffmpeg converts uploads into the 128 kbps MP3 preview and stream files. Both the app and tests need it.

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

**7. Upload a track.** In a second terminal window:

```bash
cd discovery
make upload
```

A file picker opens: choose any MP3 or WAV (there are two in `assets/audio/`). To skip the picker:

```bash
make upload FILE=assets/audio/davihugo-think-break-with-amen-break-amen-think-break-457749.mp3
```

It uploads the file as your admin user, through the API, and prints the track's share links:

```text
Uploaded "davihugo-think-break-..." (mp3, 366,352 bytes), uuid 5eae259c-....
Share links (Basic tier):
  preview   http://127.0.0.1:8000/listen/eyJ0cmFjayI6...:GvOcIVNh.../
```

**8. Play the links.** They work for anyone, without logging in:

- The quickest way: open http://127.0.0.1:8000/debug/tracks/, a development-only page listing every track with a player for each link. It's deliberately insecure, says so on the page, and only works while `DEBUG` is on.
- Paste a link into Chrome or Firefox to play it. Safari may not: it expects audio servers to support range requests, which the app doesn't yet.
- Or download and play it from the terminal with macOS's built-in player:

  ```bash
  curl -o preview.mp3 'http://127.0.0.1:8000/listen/<paste the token>/'
  afplay preview.mp3
  ```

**9. See your track list, with links,** in the browser:

1. Log in at http://127.0.0.1:8000/api-auth/login/ with the admin user.
2. Go to http://127.0.0.1:8000/api/tracks/. Each track shows its duration, format, status and `links`.

Or from the terminal:

```bash
curl -u <username>:<password> http://127.0.0.1:8000/api/tracks/
```

**10. Try the other tiers.** Basic only gets the preview. To get the stream and original links too:

1. Open http://127.0.0.1:8000/admin/, then Users, then your user.
2. Change **Tier** to Premium (or Enterprise) at the bottom, and save.
3. Reload http://127.0.0.1:8000/api/tracks/: every track now has `preview`, `stream` and `original` links. No re-upload needed.

Set it back to Basic and the stream and original links stop working, including links already shared.

## Progress

### What was done

- **Upload:** `POST /api/tracks/`, authenticated. Accepts MP3 and WAV, checks the file contents rather than its name, and enforces a 200 MB size limit. Saves a SHA-256 checksum of the original.
- **List:** `GET /api/tracks/`. Returns only the authenticated user's tracks, newest first, 50 per page, with duration, format, status and links.
- **Processing:** mutagen reads the duration, then ffmpeg converts each upload into a preview clip and a full-length stream, both 128 kbps MP3s.
- **Tiers:** every user has a tier (Basic by default), changed in the admin. Basic gets a preview link; Premium and Enterprise also get stream and original links. Links work without logging in, and the owner's tier is checked on every play.
- **Extras:** GitHub Actions builds a test image from the `Dockerfile` (Python 3.13 and ffmpeg), runs `make lint`, `make typecheck` and `make coverage` inside it on every push to main and every pull request, and uploads coverage to Codecov. `make docker-test` runs the same thing locally. Makefile targets include `make install`, `make test`, `make coverage`, `make docker-test`, `make lint`, `make typecheck`, `make format`, `make upload` and `make clean`. There's also a development-only page at `/debug/tracks/`.
- **Tests:** 49, run with `python manage.py test`.

### What still needs to be done

- **Expiring links (Enterprise, 300 to 30000 seconds):** not implemented. See *What you'd do next with more time*.
- Other known limitations and potential improvements are listed there too.

## Key decisions and trade-offs

The brief leaves some important details open. Where necessary, I've made an assumption and documented it rather than building around an unspecified requirement.

### The big assumption: who are the links for?

- The brief says what links each tier "gets", but doesn't say who opens them. I've assumed the tier belongs to the uploader, and links are for sharing: anyone the musician sends one to can play it, without an account. The listener's tier doesn't matter.
- This makes the Enterprise expiry requirement meaningful: the uploader can share a time-limited link with someone else.
- A Basic musician can share a preview. Premium and Enterprise users can also share the full stream and original. The track list itself still requires authentication.

### Tiers

A user's tier could live directly on a custom user model, in a Profile, or in a subscription model. The right choice depends on how subscriptions and billing eventually work.

What I went with for now:

- A `Profile` model, one-to-one with Django's built-in `User`, with a single `tier` field. A custom user model would also be reasonable, but Django requires it to be configured before the first migration. A real project would normally make that decision at the start.
- Everyone defaults to Basic. A signal creates the profile whenever a user is created, and a migration backfills existing users. The tier field is hidden on the admin's "Add user" page to prevent the admin trying to create a second profile.
- Deleting a user cascades to their profile and tracks. The one-to-one relationship is enforced in the database through a foreign key and unique constraint.
- I added an index on `tier` early on, then removed it before the first migration: with only three possible values, a standalone index offers little benefit for the queries currently being made.

Billing, subscription history and automatic tier allocation are outside the current implementation.

### Tracks

Tracks currently have one owner. Sharing is through public links rather than track-level collaborators or viewer permissions.

For example, Google Docs has different sharing models: anyone with a URL, specific email addresses, and signed-in collaborators with additional permissions. Something similar could eventually make sense here, but it isn't necessary for the current link-sharing model.

What I went with for now:

- Tracks have a plain integer `id` (1, 2, 3...) as the primary key, used for database relationships, admin pages and internal logs.
- Each track also has a random `uuid`, which is the only identifier that leaves the server (API responses and share-link tokens). It's also used in file paths, because the original is saved before the row is inserted, when there's no integer ID yet. The integer ID is never exposed, and a test checks this.
- Slugs are optional and unique per owner, rather than across the whole site: two producers can both have an `intro`. Missing slugs are stored as `NULL`, not `""`, so one owner can have multiple slugless tracks. That's why there's a `noqa: DJ001` on the field. Slugs can only be set in the admin for now, and nothing uses them yet.
- An `(owner, -created_at)` index supports the usual query: my tracks, newest first.

### File uploads

After the models, uploads were the first feature I built, because they're a useful end-to-end feature: they exercise authentication, validation, storage, processing and the API response. I wrote the upload tests first and committed them failing, then wrote the endpoint.

What I went with:

- The format is identified from the file's contents, never its filename or client-supplied content type. WAV is checked for its RIFF/WAVE header; MP3 is checked for an ID3 tag or MPEG frame. A text file renamed to `.mp3` is rejected.
- Header checking only establishes that the file looks like the expected format. It doesn't guarantee that the entire file is valid; ffmpeg does the subsequent decoding and conversion.
- 200 MB upload limit (a 10-minute WAV is roughly 100 MB). The application-level limit is a last line of defence; a production deployment should also enforce request-size limits at the reverse proxy or load balancer.
- The SHA-256 of the original is saved at upload, while the file is exactly what the user sent. Re-hashing the stored file later can detect accidental corruption or changes, provided the reference checksum itself remains trustworthy. SHA-256 rather than CRC because CRC isn't designed to resist deliberate modification.
- Every file for a track lives in one folder: `tracks/<owner id>/<track uuid>/original.*`, `preview.mp3`, `stream.mp3`. Filenames are chosen by the server; the user's original filename is kept for display only.
- Files aren't served directly from the media directory. Every download goes through the application, which checks access first. On disk, files are `0640` and folders `0750`, so unrelated server accounts can't read them, assuming the application runs with the appropriate user and group.
- The owner is always taken from the authenticated request, never from a user-supplied value.

### Processing a track

Processing currently runs synchronously inside the upload request.

The flow is:

1. Save the original, format, size and SHA-256 checksum.
2. Read the duration using mutagen.
3. Convert the original into a full-length stream and a preview using ffmpeg.
4. Mark the track `ready`, or `failed` if processing raises an exception.

A processing failure doesn't discard the original upload or turn the entire upload into a failed HTTP request. The track remains in the list with `failed` status, and the error is logged with its track ID and, for ffmpeg failures, ffmpeg's own error message. There isn't a retry mechanism yet; calling `process_track(track_id)` again replaces the existing generated files.

The brief asks for a 30-second preview. I've made it proportional instead, because 30 seconds of a 40-second track gives most of it away:

- Length: 15% of the track, at least 10 seconds and at most 30 seconds, but never more than half the track.
- Start: 15% of the way into the track, to skip some intros, count-ins and silence.
- Start and length are rounded to whole seconds, halves up. The half-the-track cap is rounded down, so it really is no more than half. That cap is what gives tracks under 20 seconds less than 10 seconds.
- A track of 3 minutes 20 seconds or longer gets exactly 30 seconds. A 1-minute track gets 10 seconds; an 11-second sample gets 5 seconds.
- The values are constants in `tracks/constants.py`. `preview_window()` in `tracks/audio.py` is plain arithmetic, tested for durations from 0.1 seconds to 10 minutes.

Other processing decisions:

- `process_track()` takes a track ID rather than a model instance, so it can be handed to a background worker later without changing its interface.
- Every upload gets both a preview and a stream, regardless of the uploader's tier. Tiers only control which links are returned, so upgrading works immediately for existing tracks without reprocessing.
- ffmpeg is called directly rather than through pydub, which the setup template suggested. pydub runs ffmpeg itself anyway, but loads the whole decoded track into Python memory, and on Python 3.13 needs two extra packages (pydub and `audioop-lts`).
- Settings use `libmp3lame` at 128 kbps constant bitrate, with `-vn` to discard embedded video or cover art. `-ss` is placed before `-i` for fast preview seeking.
- The original is copied out of storage into a temporary folder before ffmpeg runs, and the results are saved back through Django's storage API. Processing never relies on the storage backend having a local filesystem path.
- MP3 uploads are re-encoded too. The test MP3 is 256 kbps, and the brief asks for 128 kbps output.
- ffmpeg is therefore a runtime dependency of both the application and its tests.

### Share links

Links are signed tokens: `/listen/<token>/`. They identify the track and file type, can't be guessed or modified without invalidating the signature (while `SECRET_KEY` stays secret: see *Secret key*), and require no login.

- The token uses Django's `Signer`, without a timestamp, so the same track and file type always produce the same link. The first version used `signing.dumps()`, which adds a timestamp and changed the link on every page refresh.
- The token is signed, not encrypted. Anyone who obtains it can read the track UUID and file type, but can't alter them.
- The owner's tier is checked again on every play. A Premium link stops working if the owner downgrades to Basic.
- A preview token can't be edited into a stream token because the file type is covered by the signature. A validly signed stream token is still refused if the owner's current tier doesn't allow it.
- Every refusal returns a 404 (invalid token, insufficient tier, deleted track), so a stranger can't tell whether a track exists.
- Links are permanent bearer credentials: anyone who obtains one can use it until it becomes invalid, the track is deleted, or the owner's tier changes.
- There is currently one link per file type per track. Users can't independently create, revoke or expire multiple links to the same file.

### Other decisions

- **Pagination:** 50 tracks per page, so a large library doesn't produce one enormous response.
- **Query count:** listing takes three queries regardless of the number of tracks on the page (count, page and owner tier). A test checks this to prevent N+1 queries.
- **Tests:** tests create tracks directly in the database when testing lists and links, so they don't depend on uploads or ffmpeg. The long-track test generates a four-minute tone using ffmpeg, because the supplied samples are short.
- **Debug page:** `/debug/tracks/` lists every track with a player. It's deliberately insecure, clearly labelled, only available when `DEBUG` is enabled, and escapes user-controlled content to prevent HTML injection.
- **Upload helper:** `make upload` is a Django management command that submits through the API in-process as the first superuser. It needs no password and refuses to run unless `DEBUG` is enabled.
- **Linting and formatting:** Ruff, including its Bandit security rules (three deliberate exceptions are marked in the code with reasons), with development dependencies kept in `requirements-dev.txt` so production doesn't need them.
- **Types:** every function has type hints, checked by mypy in strict mode with the Django and DRF plugins (`make typecheck`). Where the types exposed an assumption, such as the logged-in user or a file's detected format, there's now a runtime check rather than a cast. `django-stubs-ext` is a runtime dependency because it lets Django's admin classes take type parameters.
- **Python:** 3.13, because Django 6.1 supports 3.12 to 3.14 (my default `python3` was 3.15). CI runs 3.13 too.
- **Git history:** I rewrote the history once to tidy the README, which stripped commit signatures, then re-signed the commits using their original dates. That's why GitHub shows every commit verified at the same time. Gaps in the commit history coincide with local environment setup.
- **Migrations:** switching to an integer primary key rewrote `0001_initial` rather than adding a migration, since nothing had been deployed. A live database would need a proper migration.

## What you'd do next with more time

- **Expiring links (Enterprise, 300 to 30000 seconds).** Two approaches:
  - Let the storage provider enforce expiry. S3 and CDNs support time-limited signed URLs. The application would check access, generate a signed URL with the requested expiry, and return it. Audio would then be served directly from storage rather than passing through the application.
  - Manage links ourselves with a database row containing the expiry time. Each play checks the row, allowing links to be revoked, counted and logged. This costs a database lookup per play.
  - Django's `TimestampSigner` or an S3 signed URL could provide expiry without a database, but wouldn't support early revocation without additional state.
- **Resetting links.** A `link_version` counter on the track, included in the token and incremented when links are reset, would invalidate all existing links.
- **Multiple links per track.** Links would become their own model rather than being derived from the track. Each could have its own access level, expiry, label and revocation state.
- **Per-link stats.** Store a play count and other useful metadata against each link. This would also make it possible to see which links are being used and investigate leaks.
- **Shorter links.** Redirect from a shorter, randomly generated code stored in the database, e.g. `domain.com/username/<16 random characters>`. I wouldn't derive it from the track UUID: the UUID is readable inside the current signed tokens. Use a 302 rather than a 301, because browsers can cache permanent redirects and continue using revoked destinations.
- **Background processing.** Move `process_track()` to a worker (Celery or Django's tasks framework) so large uploads don't hold the HTTP request open. Use `transaction.on_commit()` when scheduling work, and add retries for failed tracks.
- **Processing isolation.** Add ffmpeg timeouts, resource limits and a restricted execution environment. Uploaded media is untrusted input, and decoding it can consume significant CPU, memory and disk space.
- **Upload controls.** Add per-user storage quotas, upload rate limits and limits on concurrent processing. A per-file size limit alone doesn't prevent one user consuming all available storage.
- **Failure recovery.** Handle partial processing explicitly: clean up incomplete outputs, avoid exposing half-written files, and ensure database records and stored files don't diverge when operations fail.
- **Secret key.** `SECRET_KEY` is committed, so anyone with the repo can sign their own share links. The tier check still applies, but the key should come from the environment.
- **Serving files properly.** Files are streamed through Django, which doesn't handle the range requests some audio players expect. In production, nginx with `X-Accel-Redirect` or S3 could serve the bytes after the application checks access.
- **Storage.** Move to PostgreSQL instead of SQLite, and a private S3 bucket via `django-storages`. Processing and serving already read and write through Django's storage API, so the code mostly carries over, but every play would then pull bytes from S3 through the application: see *Serving files properly*.
- **Upload limits closer to the user.** Enforce request-size limits in nginx or the load balancer as well as in Python, before the application has to process the upload.
- **Full validation.** Have ffmpeg decode the whole file rather than relying on header checks and whatever decoding is required during conversion. Add limits on decoded duration and output size.
- **File cleanup.** There's no delete endpoint yet. Deleting a track (in the admin, or by deleting its owner) removes its database row but not its files on disk. Add storage cleanup, including abandoned temporary files and partial outputs.
- **Checksum scanning.** Periodically re-hash stored files and compare them with their saved SHA-256 checksums. For stronger protection, keep reference checksums somewhere an attacker who can modify the audio files can't also modify.
- **Generated asset checksums.** Save hashes for the preview and stream too, so their integrity can be checked independently of the original.
- **Logging and monitoring.** Processing failures are logged, but nothing collects them or alerts on them yet. Add structured logging, metrics and alerts for processing failures, storage usage and queue health.

## AI tools

Claude with the VSCode extension. I worked through the implementation one step at a time, committing as I went, and challenged suggestions where I disagreed.

A few examples:

- Claude suggested a UUID primary key, and I went with it at first. Near the end I changed it to an integer primary key and a separate public UUID, keeping internal database relationships simple while avoiding exposing sequential IDs.
- Claude suggested stubbing audio processing to save time. I implemented the actual ffmpeg conversion instead, with tests for bitrate and duration.
- The first preview was the first 30 seconds. I changed it to a proportional preview, starting 15% into the track, with a 10-second minimum, a 30-second maximum, and never more than half the track.
- Claude's first Makefile included a `make activate` target. It could only print the activation command: make runs in its own shell and can't activate the environment in the calling terminal, so I removed it.
- I asked for a basic HTML page behind each link, then changed my mind and had the links point directly to the audio files.