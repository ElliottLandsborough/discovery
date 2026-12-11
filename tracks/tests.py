import hashlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import timedelta
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING
from unittest.mock import Mock, patch

import mutagen
import mutagen.mp3
from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.db.models.fields.files import FieldFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotAuthenticated
from rest_framework.pagination import PageNumberPagination
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory, APITestCase

from .audio import (
    make_listening_files,
    preview_window,
    process_track,
    read_duration,
    transcode_to_mp3,
)
from .links import SIGNER, STREAM, make_token, read_token
from .management.commands import upload_track
from .models import AudioFormat, ProcessingStatus, Profile, Tier, Track
from .requests import authenticated_user
from .serializers import TrackSerializer

if TYPE_CHECKING:
    # The test client's response type: a response plus .data. Only the type stubs
    # define this name, so it's imported for the type checker alone.
    from rest_framework.response import _MonkeyPatchedResponse

AUDIO_ASSETS = Path(settings.BASE_DIR) / 'assets' / 'audio'
MP3_ASSET = AUDIO_ASSETS / 'davihugo-think-break-with-amen-break-amen-think-break-457749.mp3'
WAV_ASSET = AUDIO_ASSETS / 'KFDB1_102_FunkyDrummerBreak_00_Original_Vinyl.wav'


class ApiAuthenticationTests(APITestCase):
    """The API must be closed to anyone who isn't logged in."""

    API_ROOT = '/api/'
    TEST_USER = 'musician'
    CORRECT_PASSWORD = 'correct-password'
    WRONG_PASSWORD = 'wrong-password'

    def test_logged_out_user_is_refused(self) -> None:
        response = self.client.get(self.API_ROOT)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_logged_in_user_is_allowed(self) -> None:
        user = User.objects.create_user(self.TEST_USER, password=self.CORRECT_PASSWORD)
        self.client.force_authenticate(user)
        response = self.client.get(self.API_ROOT)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_wrong_password_is_refused(self) -> None:
        User.objects.create_user(self.TEST_USER, password=self.CORRECT_PASSWORD)
        self.client.login(username=self.TEST_USER, password=self.WRONG_PASSWORD)
        response = self.client.get(self.API_ROOT)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_correct_password_is_allowed(self) -> None:
        User.objects.create_user(self.TEST_USER, password=self.CORRECT_PASSWORD)
        self.client.login(username=self.TEST_USER, password=self.CORRECT_PASSWORD)
        response = self.client.get(self.API_ROOT)
        self.assertEqual(response.status_code, status.HTTP_200_OK)


# Uploaded files go to a throwaway folder, not the real media folder,
# and the folder is deleted after the tests.
TEST_MEDIA_ROOT = tempfile.mkdtemp(prefix='music-upload-test-media-')


# override_settings swaps MEDIA_ROOT for every test in this class only, so
# files saved by the upload endpoint land in the throwaway folder above.
@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT)
class TrackUploadTests(APITestCase):
    """POST /api/tracks/ with a multipart form: 'title' and 'file'."""

    UPLOAD_URL = '/api/tracks/'

    # Runs once, after every test in the class has finished.
    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(TEST_MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    # Runs before each test. Each test gets a fresh, empty test database
    # (APITestCase rolls back after every test), so the user is created again.
    def setUp(self) -> None:
        self.user = User.objects.create_user('musician', password='correct-password')

    def upload(self, path: Path, title: str = 'Test track') -> '_MonkeyPatchedResponse':
        """Upload a file from disk as a multipart form, the way a real client would."""
        with open(path, 'rb') as audio:
            return self.client.post(
                self.UPLOAD_URL, {'title': title, 'file': audio}, format='multipart'
            )

    def test_logged_out_user_cannot_upload(self) -> None:
        # No force_authenticate call, so this request is anonymous.
        response = self.upload(MP3_ASSET)

        # Refused by the IsAuthenticated default in settings.REST_FRAMEWORK...
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        # ...and nothing was saved.
        self.assertEqual(Track.objects.count(), 0)

    def test_user_can_upload_mp3(self) -> None:
        # Logs the client in as this user without going through a password check.
        self.client.force_authenticate(self.user)

        response = self.upload(MP3_ASSET, title='Think Break')

        # response.data is the failure message, so a 400 shows which field was wrong.
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        # .get() with no filter fails unless exactly one track exists.
        track = Track.objects.get()
        # The owner comes from the login, not from anything in the request.
        self.assertEqual(track.owner, self.user)
        self.assertEqual(track.title, 'Think Break')
        # Detected from the file's first bytes.
        self.assertEqual(track.format, AudioFormat.MP3)
        # Kept for display; the file on disk is stored under a generated name.
        self.assertEqual(track.original_filename, MP3_ASSET.name)
        # Matching sizes means the whole file arrived, not a truncated copy.
        self.assertEqual(track.file_size_bytes, MP3_ASSET.stat().st_size)
        # The file was actually written to storage, not just recorded in the database.
        assert track.original_file.name is not None
        self.assertTrue(track.original_file.storage.exists(track.original_file.name))
        # Processing ran during the upload: the duration was read from the file
        # itself (11.37 s), and the response already shows it.
        self.assertEqual(track.status, ProcessingStatus.READY)
        assert track.duration_seconds is not None
        self.assertAlmostEqual(track.duration_seconds, 11.37, places=2)
        self.assertAlmostEqual(response.data['duration_seconds'], 11.37, places=2)

    # The same checks as the MP3 test, for the other accepted format.
    def test_user_can_upload_wav(self) -> None:
        self.client.force_authenticate(self.user)

        response = self.upload(WAV_ASSET, title='Funky Drummer')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        track = Track.objects.get()
        self.assertEqual(track.owner, self.user)
        self.assertEqual(track.format, AudioFormat.WAV)
        self.assertEqual(track.original_filename, WAV_ASSET.name)
        self.assertEqual(track.file_size_bytes, WAV_ASSET.stat().st_size)
        assert track.original_file.name is not None
        self.assertTrue(track.original_file.storage.exists(track.original_file.name))
        # The Funky Drummer clip is 2.35 s long.
        self.assertEqual(track.status, ProcessingStatus.READY)
        assert track.duration_seconds is not None
        self.assertAlmostEqual(track.duration_seconds, 2.35, places=2)

    def test_upload_records_sha256_of_original(self) -> None:
        """The checksum is the SHA-256 of exactly the bytes the user sent."""
        self.client.force_authenticate(self.user)
        # Worked out independently of the app's own hashing code, straight from
        # the file on disk, so a bug in sha256_of can't make the test agree with itself.
        expected = hashlib.sha256(MP3_ASSET.read_bytes()).hexdigest()

        response = self.upload(MP3_ASSET)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        track = Track.objects.get()
        self.assertEqual(track.checksum_sha256, expected)
        # Clients get it too, so they can check a download arrived intact.
        self.assertEqual(response.data['checksum_sha256'], expected)
        # Re-hashing the stored copy gives the same answer: this is the check a
        # future corruption scan would run on every file.
        with track.original_file.open('rb') as stored:
            self.assertEqual(hashlib.sha256(stored.read()).hexdigest(), expected)

    def assert_is_128k_mp3(self, stored_file: FieldFile, expected_seconds: float) -> None:
        """Check a stored file against the spec: an MP3, at a constant 128 kbps,
        of the expected length. Read with mutagen, independently of ffmpeg."""
        with stored_file.open('rb') as audio:
            parsed = mutagen.File(audio)
        self.assertIsInstance(parsed, mutagen.mp3.MP3)
        # mutagen works the bitrate out from the file, so very short files can
        # come out as 127999; rounding to whole kbps allows for that.
        self.assertEqual(round(parsed.info.bitrate / 1000), 128)
        self.assertEqual(parsed.info.bitrate_mode, mutagen.mp3.BitrateMode.CBR)
        # MP3 encoding pads the end slightly (a few hundredths of a second).
        self.assertAlmostEqual(parsed.info.length, expected_seconds, delta=0.1)

    def test_processing_creates_128k_mp3s_next_to_the_original(self) -> None:
        self.client.force_authenticate(self.user)

        self.upload(WAV_ASSET)

        track = Track.objects.get()
        folder = f'tracks/{self.user.pk}/{track.uuid}'
        # One folder per track, with fixed names chosen by the server.
        self.assertEqual(track.original_file.name, f'{folder}/original.wav')
        self.assertEqual(track.preview_file.name, f'{folder}/preview.mp3')
        self.assertEqual(track.stream_file.name, f'{folder}/stream.mp3')
        # The WAV was transcoded, not copied: both are 128 kbps MP3s. The clip is
        # 2.35 s, so the preview can be at most half of it: 1 s.
        self.assert_is_128k_mp3(track.preview_file, expected_seconds=1)
        self.assert_is_128k_mp3(track.stream_file, expected_seconds=2.35)

    def test_mp3_uploads_are_re_encoded_at_128k(self) -> None:
        # The test MP3 is 256 kbps; the brief wants 128 kbps for every listening file.
        self.client.force_authenticate(self.user)

        self.upload(MP3_ASSET)

        track = Track.objects.get()
        # 11.37 s: the 10 s minimum would be most of the track, so the preview is
        # capped at half of it, rounded down: 5 s.
        self.assert_is_128k_mp3(track.preview_file, expected_seconds=5)
        self.assert_is_128k_mp3(track.stream_file, expected_seconds=11.37)

    def test_song_length_track_gets_a_30_second_preview_from_15_percent_in(self) -> None:
        # Both test assets are short, so generate a 4-minute tone with ffmpeg:
        # a typical song length, long enough to hit the 30-second cap.
        with tempfile.TemporaryDirectory() as workdir:
            song = Path(workdir) / 'song.wav'
            subprocess.run(
                ['ffmpeg', '-nostdin', '-loglevel', 'error',
                 '-f', 'lavfi', '-i', 'sine=frequency=440:duration=240', str(song)],
                check=True,
            )  # fmt: skip
            self.client.force_authenticate(self.user)

            # wraps= lets the real ffmpeg run while recording what it was asked to do.
            with patch('tracks.audio.transcode_to_mp3', wraps=transcode_to_mp3) as transcode:
                self.upload(song)

        track = Track.objects.get()
        assert track.duration_seconds is not None
        self.assertAlmostEqual(track.duration_seconds, 240, delta=0.1)
        # 15% of 240 s is 36 s: the preview starts at 0:36 and is capped at 30 s.
        preview_call, stream_call = transcode.call_args_list
        self.assertEqual(preview_call.args[2:], (36, 30))
        # The stream is the whole track, from the start.
        self.assertEqual(stream_call.args[2:], (0, None))
        self.assert_is_128k_mp3(track.preview_file, expected_seconds=30)
        self.assert_is_128k_mp3(track.stream_file, expected_seconds=240)

    def test_stored_files_are_not_readable_by_other_users_on_the_server(self) -> None:
        self.client.force_authenticate(self.user)

        self.upload(MP3_ASSET)

        track = Track.objects.get()
        # 0o640: the app's user can read and write, its group can read, everyone
        # else nothing. Django's default would be 0o644, readable by all.
        for stored in (track.original_file, track.preview_file, track.stream_file):
            with self.subTest(file=stored.name):
                self.assertEqual(os.stat(stored.path).st_mode & 0o777, 0o640)
        # 0o750 on the track's folder: other users can't even list what's in it.
        folder = Path(track.original_file.path).parent
        self.assertEqual(os.stat(folder).st_mode & 0o777, 0o750)

    def test_reprocessing_replaces_copies_instead_of_piling_them_up(self) -> None:
        self.client.force_authenticate(self.user)
        self.upload(MP3_ASSET)
        track = Track.objects.get()

        # e.g. after fixing a processing bug, every track is processed again.
        process_track(track.id)

        track.refresh_from_db()
        # Same names as before, not preview_a1B2c3.mp3 next to a stale preview.mp3...
        assert track.preview_file.name is not None and track.stream_file.name is not None
        self.assertEqual(Path(track.preview_file.name).name, 'preview.mp3')
        self.assertEqual(Path(track.stream_file.name).name, 'stream.mp3')
        # ...and nothing else left in the folder.
        folder = Path(track.original_file.path).parent
        self.assertEqual(
            sorted(f.name for f in folder.iterdir()),
            ['original.mp3', 'preview.mp3', 'stream.mp3'],
        )

    def test_upload_is_kept_when_processing_fails(self) -> None:
        """A file that passes the upload checks but can't be processed is still saved,
        marked failed, rather than the whole upload erroring."""
        self.client.force_authenticate(self.user)

        # Simulate a file mutagen can't read. Patched where process_track looks it up.
        with (
            patch('tracks.audio.read_duration', side_effect=ValueError('unreadable')),
            # The failure is logged with the track's ID; assertLogs checks that,
            # and also keeps the traceback out of the test output.
            self.assertLogs('tracks.audio', level='ERROR') as logs,
        ):
            response = self.upload(MP3_ASSET)

        # The upload itself succeeded: the file was valid and has been stored.
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        track = Track.objects.get()
        # Processing didn't: the track says so, with no made-up duration.
        self.assertEqual(track.status, ProcessingStatus.FAILED)
        self.assertIsNone(track.duration_seconds)
        self.assertFalse(track.preview_file)
        self.assertFalse(track.stream_file)
        self.assertEqual(response.data['status'], 'failed')
        self.assertIn(str(track.id), logs.output[0])

    def test_ffmpeg_failures_are_logged_with_ffmpegs_reason(self) -> None:
        """When ffmpeg can't convert a file, the log says why, not just 'exit status 1'."""
        self.client.force_authenticate(self.user)
        # A WAV header, so it passes the upload check, followed by junk ffmpeg can't decode.
        fake_wav = SimpleUploadedFile('broken.wav', b'RIFF\x00\x00\x00\x00WAVE' + b'junk' * 64)

        with (
            # mutagen would reject the file first; let processing reach ffmpeg.
            patch('tracks.audio.read_duration', return_value=60.0),
            self.assertLogs('tracks.audio', level='ERROR') as logs,
        ):
            response = self.client.post(
                self.UPLOAD_URL, {'title': 'Broken', 'file': fake_wav}, format='multipart'
            )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Track.objects.get().status, ProcessingStatus.FAILED)
        # ffmpeg's own explanation, which CalledProcessError alone would leave out.
        self.assertIn('Invalid data found when processing input', logs.output[0])

    def test_text_file_renamed_as_audio_is_rejected(self) -> None:
        """The file's contents decide its format, not its name."""
        self.client.force_authenticate(self.user)

        # subTest runs the checks once per name and reports each failure
        # separately, instead of stopping at the first one.
        for fake_name in ['notes.mp3', 'notes.wav']:
            with self.subTest(filename=fake_name):
                # An in-memory file: an audio name and an audio content type,
                # but plain text inside. Both labels are set by the client and
                # can't be trusted.
                fake_audio = SimpleUploadedFile(
                    fake_name, b'This is a text file, not audio.\n', content_type='audio/mpeg'
                )
                response = self.client.post(
                    self.UPLOAD_URL,
                    {'title': 'Not audio', 'file': fake_audio},
                    format='multipart',
                )

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                # The error is reported against the 'file' field, so a client
                # can show it next to the right input.
                self.assertIn('file', response.data)
                self.assertEqual(Track.objects.count(), 0)


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT)
class TrackUploadEdgeCaseTests(APITestCase):
    """Checks that normal uploads never reach, because an earlier step already
    guards them. Each is tested on its own, so it still works if that changes."""

    def setUp(self) -> None:
        self.user = User.objects.create_user('musician', password='correct-password')

    def unprocessed_track(self, contents: bytes) -> Track:
        """A track whose stored original holds these bytes, with nothing processed yet."""
        track = Track(
            owner=self.user,
            title='Unprocessed',
            original_filename='upload.mp3',
            format=AudioFormat.MP3,
            file_size_bytes=len(contents),
        )
        track.original_file.save('original.mp3', ContentFile(contents), save=False)
        track.save()
        return track

    def test_files_over_the_size_limit_are_rejected(self) -> None:
        self.client.force_authenticate(self.user)
        # Lower the limit rather than upload 200 MB in a test.
        with patch('tracks.serializers.MAX_UPLOAD_BYTES', 1000), open(MP3_ASSET, 'rb') as audio:
            response = self.client.post(
                '/api/tracks/', {'title': 'Too big', 'file': audio}, format='multipart'
            )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('too large', str(response.data['file']))
        self.assertEqual(Track.objects.count(), 0)

    def test_create_refuses_a_file_that_isnt_audio(self) -> None:
        # validate_file() refuses these first; create() checks again rather than
        # saving a track with no format.
        not_audio = SimpleUploadedFile('notes.mp3', b'This is a text file, not audio.\n')

        with self.assertRaises(serializers.ValidationError):
            TrackSerializer().create({'title': 'Not audio', 'file': not_audio, 'owner': self.user})
        self.assertEqual(Track.objects.count(), 0)

    def test_reading_the_duration_of_an_unrecognised_file_fails_clearly(self) -> None:
        # mutagen returns None when it can't tell what kind of file it is at all.
        # (A broken file of a kind it recognises raises mutagen's own error.)
        # Stored originals are always named .mp3 or .wav, so fake that result.
        track = self.unprocessed_track(b'not audio at all')

        with (
            patch('tracks.audio.mutagen.File', return_value=None),
            self.assertRaisesMessage(ValueError, 'mutagen could not read the file as audio'),
        ):
            read_duration(track)

    def test_listening_files_need_the_duration_first(self) -> None:
        track = self.unprocessed_track(MP3_ASSET.read_bytes())

        with self.assertRaisesMessage(ValueError, 'read the duration before making'):
            make_listening_files(track)
        self.assertFalse(track.preview_file)


class TrackListTests(APITestCase):
    """GET /api/tracks/ lists the logged-in user's tracks, newest first, in pages."""

    LIST_URL = '/api/tracks/'

    def setUp(self) -> None:
        # Two users, so every test can check that one never sees the other's tracks.
        self.user = User.objects.create_user('musician', password='correct-password')
        self.other_user = User.objects.create_user('someone-else', password='correct-password')

    def make_track(
        self,
        owner: User,
        title: str,
        audio_format: str = AudioFormat.MP3,
        duration_seconds: float | None = None,
    ) -> Track:
        """Create a track straight in the database, skipping the upload endpoint.

        Listing only reads database rows, so no real file is needed: original_file
        just holds a path. This keeps these tests fast and independent of the
        upload code.
        """
        return Track.objects.create(
            owner=owner,
            title=title,
            original_file=f'tracks/{owner.pk}/{title}.{audio_format}',
            original_filename=f'{title}.{audio_format}',
            format=audio_format,
            file_size_bytes=1000,
            duration_seconds=duration_seconds,
        )

    def test_logged_out_user_cannot_list(self) -> None:
        self.make_track(self.user, 'Private demo')

        response = self.client.get(self.LIST_URL)

        # Refused outright: no partial or empty list for anonymous users.
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_user_with_no_tracks_gets_an_empty_list(self) -> None:
        # Another user's track exists, but this user has none of their own.
        self.make_track(self.other_user, 'Not mine')
        self.client.force_authenticate(self.user)

        response = self.client.get(self.LIST_URL)

        # An empty list is a normal answer, not an error.
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 0)
        self.assertEqual(response.data['results'], [])

    def test_user_only_sees_their_own_tracks(self) -> None:
        # The most important list test: one user's tracks must never leak to another.
        mine = self.make_track(self.user, 'Mine')
        self.make_track(self.other_user, 'Theirs')
        self.client.force_authenticate(self.user)

        response = self.client.get(self.LIST_URL)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        # Compare UUIDs, not titles: two users could give tracks the same title.
        returned_uuids = [track['uuid'] for track in response.data['results']]
        self.assertEqual(returned_uuids, [str(mine.uuid)])

    def test_list_includes_duration_and_format(self) -> None:
        # The brief asks for both in the list.
        self.make_track(self.user, 'Loop', audio_format=AudioFormat.WAV, duration_seconds=7.5)
        self.client.force_authenticate(self.user)

        response = self.client.get(self.LIST_URL)

        track = response.data['results'][0]
        self.assertEqual(track['format'], 'wav')
        self.assertEqual(track['duration_seconds'], 7.5)

    def test_duration_is_null_until_processing_has_run(self) -> None:
        # A track that hasn't been processed yet has no duration. The API says so
        # with null rather than a made-up 0, and the status shows why.
        self.make_track(self.user, 'Just uploaded', duration_seconds=None)
        self.client.force_authenticate(self.user)

        response = self.client.get(self.LIST_URL)

        track = response.data['results'][0]
        self.assertIsNone(track['duration_seconds'])
        self.assertEqual(track['status'], 'pending')

    def test_tracks_are_listed_newest_first(self) -> None:
        older = self.make_track(self.user, 'Older')
        newer = self.make_track(self.user, 'Newer')
        # Set the times explicitly: two tracks created in the same instant would
        # make the order depend on luck. update() skips auto_now_add.
        now = timezone.now()
        Track.objects.filter(pk=older.pk).update(created_at=now - timedelta(days=1))
        Track.objects.filter(pk=newer.pk).update(created_at=now)
        self.client.force_authenticate(self.user)

        response = self.client.get(self.LIST_URL)

        titles = [track['title'] for track in response.data['results']]
        self.assertEqual(titles, ['Newer', 'Older'])

    def test_stored_file_path_is_not_exposed(self) -> None:
        # The list must not reveal where files live on disk or give a direct link
        # to the original: access to files is decided by tier, not by the list.
        self.make_track(self.user, 'Secret path')
        self.client.force_authenticate(self.user)

        response = self.client.get(self.LIST_URL)

        track = response.data['results'][0]
        self.assertNotIn('original_file', track)
        self.assertNotIn('file', track)

    def test_tracks_are_identified_by_uuid_never_by_integer_id(self) -> None:
        # Internally tracks have an ordinary integer id (1, 2, 3...), which is what
        # developers see in the admin, logs and database. Outside the server only
        # the random UUID is used, so nobody can count tracks or guess the next one.
        track = self.make_track(self.user, 'Mine')
        self.client.force_authenticate(self.user)

        response = self.client.get(self.LIST_URL)

        listed = response.data['results'][0]
        self.assertNotIn('id', listed)
        self.assertEqual(listed['uuid'], str(track.uuid))
        self.assertIsInstance(track.id, int)

    # PageNumberPagination reads PAGE_SIZE once, when Django starts, so changing the
    # setting in a test has no effect; patching the class attribute does.
    @patch.object(PageNumberPagination, 'page_size', 2)
    def test_long_lists_are_split_into_pages(self) -> None:
        # A small page size for the test, so three tracks are enough to need a second page.
        for number in range(3):
            self.make_track(self.user, f'Track {number}')
        self.client.force_authenticate(self.user)

        first_page = self.client.get(self.LIST_URL)
        second_page = self.client.get(first_page.data['next'])

        # count is the total across all pages; each page holds at most PAGE_SIZE.
        self.assertEqual(first_page.data['count'], 3)
        self.assertEqual(len(first_page.data['results']), 2)
        self.assertEqual(len(second_page.data['results']), 1)
        self.assertIsNone(second_page.data['next'])

    def test_number_of_queries_does_not_grow_with_the_number_of_tracks(self) -> None:
        # Guards against the "N+1 queries" problem: a list that runs one extra
        # query per track gets slower with every upload. However many tracks
        # there are, listing should take the same small number of queries:
        # one to count them for the page, one to fetch the page, and one for
        # the user's tier (which decides each track's links).
        for number in range(10):
            self.make_track(self.user, f'Track {number}')
        # A freshly loaded user, as a real request would have: self.user already
        # holds its profile in memory, which would hide the tier query.
        self.client.force_authenticate(User.objects.get(pk=self.user.pk))

        with self.assertNumQueries(3):
            response = self.client.get(self.LIST_URL)

        self.assertEqual(len(response.data['results']), 10)


def make_ready_track(owner: User, title: str = 'Demo') -> Track:
    """A processed track whose three files hold recognisable bytes."""
    track = Track(
        owner=owner,
        title=title,
        original_filename='demo.wav',
        format=AudioFormat.WAV,
        file_size_bytes=14,
        status=ProcessingStatus.READY,
    )
    track.original_file.save('original.wav', ContentFile(b'original-bytes'), save=False)
    track.preview_file.save('preview.mp3', ContentFile(b'preview-bytes'), save=False)
    track.stream_file.save('stream.mp3', ContentFile(b'stream-bytes'), save=False)
    track.save()
    return track


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT)
class TrackLinkTests(APITestCase):
    """Each tier gets the right links, and the links work for anyone who has them.

    Tracks are built straight in the database with small placeholder files, so
    these tests are about links and access, not about upload or ffmpeg.
    """

    LIST_URL = '/api/tracks/'

    def setUp(self) -> None:
        self.user = User.objects.create_user('musician', password='correct-password')

    def set_tier(self, user: User, tier: str) -> None:
        Profile.objects.filter(user=user).update(tier=tier)

    def links_in_list(self) -> dict[str, str]:
        """The links the owner sees for their (only) track in GET /api/tracks/."""
        # Load the user fresh, as a real request does, so a tier changed with
        # set_tier() is seen (self.user still holds its old profile in memory).
        self.client.force_authenticate(User.objects.get(pk=self.user.pk))
        response = self.client.get(self.LIST_URL)
        self.client.force_authenticate(None)  # log out again: links are for strangers
        links: dict[str, str] = response.data['results'][0]['links']
        return links

    def fetch(self, url: str) -> tuple[int, bytes]:
        """Fetch a link as an anonymous visitor; returns (status, body bytes)."""
        response = self.client.get(url)
        # getvalue() reads the whole body, including a streamed file response's.
        body = response.getvalue() if response.status_code == 200 else b''
        return response.status_code, body

    # --- Which links each tier gets ---

    def test_basic_gets_only_the_preview_link(self) -> None:
        make_ready_track(self.user)

        self.assertEqual(set(self.links_in_list()), {'preview'})

    def test_premium_gets_preview_stream_and_original_links(self) -> None:
        self.set_tier(self.user, Tier.PREMIUM)
        make_ready_track(self.user)

        self.assertEqual(set(self.links_in_list()), {'preview', 'stream', 'original'})

    def test_enterprise_gets_everything_premium_gets(self) -> None:
        self.set_tier(self.user, Tier.ENTERPRISE)
        make_ready_track(self.user)

        self.assertEqual(set(self.links_in_list()), {'preview', 'stream', 'original'})

    def test_no_links_to_files_that_dont_exist_yet(self) -> None:
        # A track still waiting for processing has an original but no preview.
        self.set_tier(self.user, Tier.PREMIUM)
        track = make_ready_track(self.user)
        Track.objects.filter(pk=track.pk).update(
            preview_file='', stream_file='', status=ProcessingStatus.PENDING
        )

        self.assertEqual(set(self.links_in_list()), {'original'})

    # --- The links themselves ---

    def test_links_play_the_right_file_for_anyone_without_logging_in(self) -> None:
        self.set_tier(self.user, Tier.PREMIUM)
        make_ready_track(self.user)
        links = self.links_in_list()

        # self.client is logged out here: these are what a stranger would get.
        expected = {
            'preview': b'preview-bytes',
            'stream': b'stream-bytes',
            'original': b'original-bytes',
        }
        for kind, body in expected.items():
            with self.subTest(link=kind):
                self.assertEqual(self.fetch(links[kind]), (200, body))

    def test_the_same_file_always_gets_the_same_link(self) -> None:
        # A musician who looks at their tracks twice should see the same links,
        # not a new one each time (confusing to share, and defeats caching).
        make_ready_track(self.user)

        first = self.links_in_list()['preview']
        with patch('django.core.signing.time.time', return_value=time.time() + 3600):
            an_hour_later = self.links_in_list()['preview']

        self.assertEqual(first, an_hour_later)

    def test_link_tokens_carry_the_uuid_not_the_integer_id(self) -> None:
        # Tokens are signed but readable, so an integer id inside one would tell
        # anyone roughly how many tracks exist.
        track = make_ready_track(self.user)
        token = self.links_in_list()['preview'].rstrip('/').rsplit('/', 1)[1]

        self.assertEqual(read_token(token), (str(track.uuid), 'preview'))

    def test_links_are_absolute_urls_a_musician_can_paste_anywhere(self) -> None:
        make_ready_track(self.user)

        self.assertTrue(self.links_in_list()['preview'].startswith('http://testserver/listen/'))

    def test_audio_is_served_as_audio_with_a_readable_file_name(self) -> None:
        make_ready_track(self.user, title='Think Break')

        response = self.client.get(self.links_in_list()['preview'])

        self.assertEqual(response['Content-Type'], 'audio/mpeg')
        # Played in the browser (inline), with a sensible name if it's saved.
        self.assertEqual(
            response['Content-Disposition'], 'inline; filename="think-break-preview.mp3"'
        )

    # --- What links must not allow ---

    def test_an_edited_or_made_up_token_is_refused(self) -> None:
        make_ready_track(self.user)
        preview_link = self.links_in_list()['preview']
        # Change one character of the token: the signature no longer matches.
        token = preview_link.rstrip('/').rsplit('/', 1)[1]
        edited = token[:-1] + ('A' if token[-1] != 'A' else 'B')

        self.assertEqual(self.fetch(f'/listen/{edited}/')[0], 404)
        self.assertEqual(self.fetch('/listen/not-a-real-token/')[0], 404)

    def test_a_link_to_a_file_that_isnt_made_yet_is_refused(self) -> None:
        # A Premium track still being processed: the original exists, the stream doesn't.
        self.set_tier(self.user, Tier.PREMIUM)
        track = make_ready_track(self.user)
        track.stream_file.delete(save=True)

        self.assertEqual(self.fetch(f'/listen/{make_token(track, STREAM)}/')[0], 404)

    def test_a_signed_token_for_an_unknown_kind_of_file_is_refused(self) -> None:
        # Only tracks.links signs tokens, so this can't come from outside; if a
        # bug ever made one, it's a 404 like any other bad token, not a crash.
        track = make_ready_track(self.user)
        token = SIGNER.sign_object({'track': str(track.uuid), 'file': 'lyrics'})

        self.assertEqual(self.fetch(f'/listen/{token}/')[0], 404)

    def test_basic_track_cant_be_streamed_even_with_a_validly_signed_stream_link(self) -> None:
        # Belt and braces: even a correctly signed stream link (say, made before
        # a bug fix) is refused, because the owner's tier is checked on every play.
        track = make_ready_track(self.user)
        stream_link = reverse('listen', args=[make_token(track, 'stream')])

        self.assertEqual(self.fetch(stream_link)[0], 404)

    def test_downgrading_turns_off_links_the_new_tier_doesnt_include(self) -> None:
        self.set_tier(self.user, Tier.PREMIUM)
        make_ready_track(self.user)
        links = self.links_in_list()
        self.assertEqual(self.fetch(links['stream'])[0], 200)

        self.set_tier(self.user, Tier.BASIC)

        # Already-shared premium links stop working at once...
        self.assertEqual(self.fetch(links['stream'])[0], 404)
        self.assertEqual(self.fetch(links['original'])[0], 404)
        # ...while the preview, which Basic still includes, keeps working.
        self.assertEqual(self.fetch(links['preview'])[0], 200)

    def test_refusals_look_the_same_as_a_missing_track(self) -> None:
        # A deleted track and a forbidden file both give 404, so a stranger
        # can't use the responses to learn which tracks exist.
        track = make_ready_track(self.user)
        preview_link = self.links_in_list()['preview']
        track.delete()

        self.assertEqual(self.fetch(preview_link)[0], 404)


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT, DEBUG=True)
class DebugTracksPageTests(APITestCase):
    """GET /debug/tracks/: the development-only page listing every track."""

    URL = '/debug/tracks/'

    def setUp(self) -> None:
        self.basic_user = User.objects.create_user('basic-musician', password='pw')
        self.premium_user = User.objects.create_user('premium-musician', password='pw')
        Profile.objects.filter(user=self.premium_user).update(tier=Tier.PREMIUM)

    @override_settings(DEBUG=False)
    def test_page_does_not_exist_when_debug_is_off(self) -> None:
        # Django's test runner turns DEBUG off anyway; this makes it explicit.
        # A real deployment has DEBUG off, so the page can't leak tracks there.
        make_ready_track(self.basic_user)

        self.assertEqual(self.client.get(self.URL).status_code, 404)

    def test_page_warns_that_it_is_insecure(self) -> None:
        response = self.client.get(self.URL)

        self.assertContains(response, 'This page should not really exist. It is insecure')

    def test_empty_page_says_to_upload_a_track_first(self) -> None:
        response = self.client.get(self.URL)

        self.assertContains(response, 'No tracks yet')
        self.assertContains(response, 'make upload')

    def test_lists_every_users_tracks_without_logging_in(self) -> None:
        make_ready_track(self.basic_user, title='Basic Beat')
        make_ready_track(self.premium_user, title='Premium Groove')

        # Not logged in: the page is deliberately open (and only exists in DEBUG).
        response = self.client.get(self.URL)

        self.assertContains(response, 'Basic Beat')
        self.assertContains(response, 'Premium Groove')

    def test_each_track_gets_a_player_for_each_link_its_owners_tier_allows(self) -> None:
        make_ready_track(self.basic_user, title='Basic Beat')
        make_ready_track(self.premium_user, title='Premium Groove')

        page = self.client.get(self.URL).content.decode()

        # Basic: 1 link (preview). Premium: 3 (preview, stream, original).
        self.assertEqual(page.count('<audio controls'), 4)
        # The players use the same public /listen/ links the API hands out.
        self.assertEqual(page.count('src="http://testserver/listen/'), 4)

    def test_track_details_are_escaped(self) -> None:
        # Titles come from users. Unescaped, this one would run in the browser
        # of anyone who opened the page.
        make_ready_track(self.basic_user, title='<script>alert(1)</script>')

        response = self.client.get(self.URL)

        self.assertNotContains(response, '<script>alert(1)</script>')
        self.assertContains(response, '&lt;script&gt;alert(1)&lt;/script&gt;')

    def test_one_query_however_many_tracks(self) -> None:
        # Tracks, owners and tiers all come back in a single query.
        for number in range(5):
            make_ready_track(self.premium_user, title=f'Track {number}')

        with self.assertNumQueries(1):
            self.client.get(self.URL)


class PreviewWindowTests(SimpleTestCase):
    """Where the preview starts and how long it lasts, for tracks of any length.

    preview_window() is plain arithmetic, so these run without the database,
    files or ffmpeg. SimpleTestCase is Django's test class for that.
    """

    def test_preview_start_and_length(self) -> None:
        # (track length in seconds, expected (start, length) in whole seconds)
        cases = [
            # Under 2 s: half the track rounds down to 0, so the 1 s floor applies,
            # from the start. ffmpeg stops at the end of the audio, so a 0.5 s
            # track's preview is the whole track.
            (0.5, (0, 1)),
            (2.35, (0, 1)),
            # Short clips: the 10 s minimum would give most of the track away, so
            # the preview is capped at half. 10 s -> 5 s; starting 15% in is
            # exactly 1.5 s, and halves round up, to 2.
            (10, (2, 5)),
            # 11.37 s: half is 5.69, rounded *down* to 5 so it really is no more
            # than half. Starts 15% in: 1.7 s, rounds to 2.
            (11.37, (2, 5)),
            # Just under 20 s, half is still under 10 s...
            (19.9, (3, 9)),
            # ...and from 20 s the full 10 s minimum fits.
            (20, (3, 10)),
            # Starting 15% into 30 s is 4.5 s: halves round up, to 5. Python's own
            # round() would give 4 (it rounds halves to the nearest even number).
            (30, (5, 10)),
            # 15% of 45 s is 6.75 s, below the 10 s minimum.
            (45, (7, 10)),
            # 2 minutes: 15% is 18 s, between the minimum and the maximum, so used as is.
            (120, (18, 18)),
            # 3 min 20 s is the length where 15% is exactly 30 s.
            (200, (30, 30)),
            # An average 4-minute song: 15% would be 36 s, capped at 30.
            # It still starts 15% in, at 0:36.
            (240, (36, 30)),
            # A 10-minute track: still 30 s, from 1:30.
            (600, (90, 30)),
        ]
        for duration, expected in cases:
            with self.subTest(duration=duration):
                self.assertEqual(preview_window(duration), expected)

    def test_preview_rules_hold_for_every_track_length(self) -> None:
        # Every length from 0.1 s to 10 min, in tenths of a second, against the
        # rules themselves rather than worked examples.
        for tenths in range(1, 6001):
            duration = tenths / 10
            start, length = preview_window(duration)
            with self.subTest(duration=duration):
                # Always at least 1 s, and never more than 30 s.
                self.assertGreaterEqual(length, 1)
                self.assertLessEqual(length, 30)
                # From 20 s up, there's room for the full 10 s minimum.
                if duration >= 20:
                    self.assertGreaterEqual(length, 10)
                # From 2 s up, never more than half the track. (Below 2 s, the
                # 1 s floor wins.)
                if duration >= 2:
                    self.assertLessEqual(length, duration / 2)
                # The clip starts within the track and ends before it does.
                self.assertGreaterEqual(start, 0)
                if duration >= 1:
                    self.assertLessEqual(start + length, duration)


# The command posts as 127.0.0.1:8000. Outside tests, DEBUG allows that host on
# its own, but only while ALLOWED_HOSTS is empty, and the test runner adds
# 'testserver' to it. So the host is allowed explicitly here.
@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT, DEBUG=True, ALLOWED_HOSTS=['127.0.0.1'])
class UploadTrackCommandTests(APITestCase):
    """`make upload`: python manage.py upload_track, run in-process here.

    It runs only with DEBUG on, so the class turns it on; the test runner
    otherwise runs everything with DEBUG off.
    """

    def setUp(self) -> None:
        self.admin = User.objects.create_superuser('admin', password='admin-password')

    def run_command(self, *args: str) -> str:
        """Run upload_track with these arguments and return what it printed."""
        output = io.StringIO()
        call_command('upload_track', *args, stdout=output)
        return output.getvalue()

    def test_uploads_through_the_api_and_prints_the_share_links(self) -> None:
        output = self.run_command(str(MP3_ASSET), '--title', 'Amen')

        track = Track.objects.get()
        # The first superuser, as "the admin user" from the setup steps.
        self.assertEqual(track.owner, self.admin)
        self.assertEqual(track.title, 'Amen')
        self.assertEqual(track.status, ProcessingStatus.READY)
        self.assertIn('Uploaded "Amen" (mp3, 366,352 bytes)', output)
        # Basic tier: a preview link only, pointing at the dev server.
        self.assertIn('Share links (Basic tier):', output)
        self.assertIn('preview   http://127.0.0.1:8000/listen/', output)
        self.assertNotIn('stream ', output)

    def test_uploads_as_another_user_when_asked(self) -> None:
        alice = User.objects.create_user('alice', password='alice-password')

        self.run_command(str(MP3_ASSET), '--user', 'alice')

        self.assertEqual(Track.objects.get().owner, alice)

    def test_refuses_to_run_without_debug(self) -> None:
        with (
            self.settings(DEBUG=False),
            self.assertRaisesMessage(CommandError, 'only runs with DEBUG on'),
        ):
            self.run_command(str(MP3_ASSET))
        self.assertEqual(Track.objects.count(), 0)

    def test_needs_an_admin_user(self) -> None:
        self.admin.delete()

        with self.assertRaisesMessage(CommandError, 'No admin user yet'):
            self.run_command(str(MP3_ASSET))

    def test_refuses_an_unknown_user(self) -> None:
        with self.assertRaisesMessage(CommandError, 'No user called nobody.'):
            self.run_command(str(MP3_ASSET), '--user', 'nobody')

    def test_refuses_a_path_that_isnt_a_file(self) -> None:
        with self.assertRaisesMessage(CommandError, 'Not a file: /no/such/song.mp3'):
            self.run_command('/no/such/song.mp3')

    def test_stops_when_no_file_is_chosen_in_the_picker(self) -> None:
        with (
            patch('tracks.management.commands.upload_track.pick_file', return_value=''),
            self.assertRaisesMessage(CommandError, 'No file chosen.'),
        ):
            self.run_command()

    def test_reports_why_the_api_refused_the_upload(self) -> None:
        with tempfile.TemporaryDirectory() as workdir:
            not_audio = Path(workdir) / 'notes.mp3'
            not_audio.write_text('This is a text file, not audio.\n')

            with self.assertRaisesMessage(
                CommandError, 'Upload refused (400): file: File must be an MP3 or WAV audio file.'
            ):
                self.run_command(str(not_audio))
        self.assertEqual(Track.objects.count(), 0)


class FilePickerTests(SimpleTestCase):
    """How upload_track asks for a file when no path is given.

    Each picker is faked, so these run the same on any machine, with or
    without a desktop, and never open a real dialog.
    """

    MODULE = 'tracks.management.commands.upload_track'

    def test_native_picker_returns_the_chosen_path(self) -> None:
        chosen = subprocess.CompletedProcess([], returncode=0, stdout='/music/song.mp3\n')
        with (
            patch(f'{self.MODULE}.platform.system', return_value='Darwin'),
            patch(f'{self.MODULE}.subprocess.run', return_value=chosen),
        ):
            self.assertEqual(upload_track.pick_with_native_dialog(), '/music/song.mp3')

    def test_native_picker_returns_nothing_when_cancelled(self) -> None:
        # The pickers all exit non-zero when the user cancels.
        cancelled = subprocess.CompletedProcess([], returncode=1, stdout='')
        with (
            patch(f'{self.MODULE}.platform.system', return_value='Windows'),
            patch(f'{self.MODULE}.subprocess.run', return_value=cancelled),
        ):
            self.assertEqual(upload_track.pick_with_native_dialog(), '')

    def test_no_native_picker_on_a_linux_without_zenity_or_kdialog(self) -> None:
        with (
            patch(f'{self.MODULE}.platform.system', return_value='Linux'),
            patch(f'{self.MODULE}.shutil.which', return_value=None),
        ):
            self.assertIsNone(upload_track.pick_with_native_dialog())

    def test_native_picker_that_cant_start_counts_as_unavailable(self) -> None:
        with (
            patch(f'{self.MODULE}.platform.system', return_value='Linux'),
            patch(f'{self.MODULE}.shutil.which', return_value='/usr/bin/zenity'),
            patch(f'{self.MODULE}.subprocess.run', side_effect=OSError),
        ):
            self.assertIsNone(upload_track.pick_with_native_dialog())

    def test_tkinter_picker_without_a_display_counts_as_unavailable(self) -> None:
        # A stand-in tkinter whose window can't open, as over SSH. A real one
        # isn't installed everywhere (Homebrew's Python, the Docker image).
        fake_tkinter = ModuleType('tkinter')
        tcl_error = type('TclError', (Exception,), {})
        vars(fake_tkinter).update(
            TclError=tcl_error, Tk=Mock(side_effect=tcl_error), filedialog=ModuleType('filedialog')
        )
        with patch.dict(sys.modules, {'tkinter': fake_tkinter}):
            self.assertIsNone(upload_track.pick_with_tkinter())

    def test_uses_the_first_picker_that_is_available(self) -> None:
        with (
            patch(f'{self.MODULE}.pick_with_native_dialog', return_value=None),
            patch(f'{self.MODULE}.pick_with_tkinter', return_value='/music/break.wav'),
        ):
            self.assertEqual(upload_track.pick_file(), '/music/break.wav')

    def test_falls_back_to_typing_a_path_without_any_picker(self) -> None:
        # Quotes are removed, as when a file is dragged into the terminal.
        with (
            patch(f'{self.MODULE}.pick_with_native_dialog', return_value=None),
            patch(f'{self.MODULE}.pick_with_tkinter', return_value=None),
            patch('builtins.input', return_value="'/music/song.mp3' "),
        ):
            self.assertEqual(upload_track.pick_file(), '/music/song.mp3')


class UserAdminTests(TestCase):
    """The tier is edited on the user's admin page, but not while adding a user."""

    def setUp(self) -> None:
        self.admin = User.objects.create_superuser('admin', password='admin-password')
        self.client.force_login(self.admin)

    def test_tier_is_on_the_user_edit_page(self) -> None:
        response = self.client.get(reverse('admin:auth_user_change', args=[self.admin.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="profile-0-tier"')

    def test_tier_is_not_on_the_add_user_page(self) -> None:
        # The signal creates the profile when the user is saved; an inline here
        # would try to create a second one.
        response = self.client.get(reverse('admin:auth_user_add'))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'profile-0-tier')


class AuthenticatedUserTests(SimpleTestCase):
    """authenticated_user() refuses rather than returning an anonymous user."""

    def test_an_anonymous_request_is_refused(self) -> None:
        anonymous = Request(APIRequestFactory().get('/api/tracks/'))

        with self.assertRaises(NotAuthenticated):
            authenticated_user(anonymous)
