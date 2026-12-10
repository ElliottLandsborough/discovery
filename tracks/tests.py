import shutil
import tempfile
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from .models import AudioFormat, Track

AUDIO_ASSETS = Path(settings.BASE_DIR) / 'assets' / 'audio'
MP3_ASSET = AUDIO_ASSETS / 'davihugo-think-break-with-amen-break-amen-think-break-457749.mp3'
WAV_ASSET = AUDIO_ASSETS / 'KFDB1_102_FunkyDrummerBreak_00_Original_Vinyl.wav'


class ApiAuthenticationTests(APITestCase):
    """The API must be closed to anyone who isn't logged in."""

    API_ROOT = '/api/'
    TEST_USER = 'musician'
    CORRECT_PASSWORD = 'correct-password'
    WRONG_PASSWORD = 'wrong-password'

    def test_logged_out_user_is_refused(self):
        response = self.client.get(self.API_ROOT)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_logged_in_user_is_allowed(self):
        user = User.objects.create_user(self.TEST_USER, password=self.CORRECT_PASSWORD)
        self.client.force_authenticate(user)
        response = self.client.get(self.API_ROOT)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_wrong_password_is_refused(self):
        User.objects.create_user(self.TEST_USER, password=self.CORRECT_PASSWORD)
        self.client.login(username=self.TEST_USER, password=self.WRONG_PASSWORD)
        response = self.client.get(self.API_ROOT)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_correct_password_is_allowed(self):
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
    def tearDownClass(cls):
        shutil.rmtree(TEST_MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    # Runs before each test. Each test gets a fresh, empty test database
    # (APITestCase rolls back after every test), so the user is created again.
    def setUp(self):
        self.user = User.objects.create_user('musician', password='correct-password')

    def upload(self, path, title='Test track'):
        """Upload a file from disk as a multipart form, the way a real client would."""
        with open(path, 'rb') as audio:
            return self.client.post(
                self.UPLOAD_URL, {'title': title, 'file': audio}, format='multipart'
            )

    def test_logged_out_user_cannot_upload(self):
        # No force_authenticate call, so this request is anonymous.
        response = self.upload(MP3_ASSET)

        # Refused by the IsAuthenticated default in settings.REST_FRAMEWORK...
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        # ...and nothing was saved.
        self.assertEqual(Track.objects.count(), 0)

    def test_user_can_upload_mp3(self):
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
        self.assertTrue(track.original_file.storage.exists(track.original_file.name))

    # The same checks as the MP3 test, for the other accepted format.
    def test_user_can_upload_wav(self):
        self.client.force_authenticate(self.user)

        response = self.upload(WAV_ASSET, title='Funky Drummer')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        track = Track.objects.get()
        self.assertEqual(track.owner, self.user)
        self.assertEqual(track.format, AudioFormat.WAV)
        self.assertEqual(track.original_filename, WAV_ASSET.name)
        self.assertEqual(track.file_size_bytes, WAV_ASSET.stat().st_size)
        self.assertTrue(track.original_file.storage.exists(track.original_file.name))

    def test_text_file_renamed_as_audio_is_rejected(self):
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
