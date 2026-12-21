"""Upload a track as a local admin user, picking the file in a dialog.

    python manage.py upload_track                  # opens a file picker
    python manage.py upload_track path/to/song.mp3 # skips the picker
    python manage.py upload_track --user alice     # upload as someone else

The upload goes through the real API endpoint (URL routing, view, serializer and
validation), called in-process with Django's test client rather than over the
network, so it needs no password and no running server. It is a local
development tool: it logs in as a user without a password, and refuses to run
unless DEBUG is on.
"""

import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any, TypedDict

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError, CommandParser
from rest_framework.test import APIClient

UPLOAD_URL = '/api/tracks/'
LIST_URL = 'http://127.0.0.1:8000/api/tracks/'
PROMPT = 'Choose a track to upload (MP3 or WAV)'


class UploadedTrack(TypedDict):
    """The fields of the API's response to an upload that this command prints."""

    uuid: str
    title: str
    format: str
    file_size_bytes: int
    status: str
    links: dict[str, str]


def pick_with_native_dialog() -> str | None:
    """Use the operating system's own file picker, without extra Python packages.

    Returns the chosen path, '' if the user cancelled, or None if no native
    picker is available here.
    """
    system = platform.system()
    if system == 'Darwin':
        command = [
            'osascript',
            '-e',
            f'POSIX path of (choose file with prompt "{PROMPT}" '
            'of type {"public.mp3", "com.microsoft.waveform-audio"})',
        ]
    elif system == 'Windows':
        command = [
            'powershell',
            '-NoProfile',
            '-Command',
            'Add-Type -AssemblyName System.Windows.Forms;'
            '$d = New-Object System.Windows.Forms.OpenFileDialog;'
            f"$d.Title = '{PROMPT}';"
            "$d.Filter = 'Audio (*.mp3;*.wav)|*.mp3;*.wav|All files (*.*)|*.*';"
            'if ($d.ShowDialog() -eq "OK") { $d.FileName }',
        ]
    elif shutil.which('zenity'):  # GNOME and most Linux desktops
        command = [
            'zenity',
            '--file-selection',
            f'--title={PROMPT}',
            '--file-filter=Audio | *.mp3 *.wav',
        ]
    elif shutil.which('kdialog'):  # KDE
        command = ['kdialog', '--title', PROMPT, '--getopenfilename', '.', '*.mp3 *.wav']
    else:
        return None

    try:
        # S603: one of the fixed commands above, as a list with no shell.
        result = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    except OSError:
        return None
    # All of these exit non-zero when the user cancels.
    return result.stdout.strip() if result.returncode == 0 else ''


def pick_with_tkinter() -> str | None:
    """Python's built-in GUI toolkit; not installed with every Python (e.g. Homebrew's)."""
    try:
        import tkinter
        from tkinter import filedialog
    except ImportError:
        return None
    try:
        root = tkinter.Tk()
    except tkinter.TclError:  # no display, e.g. over SSH
        return None
    root.withdraw()
    root.attributes('-topmost', True)  # open in front of the terminal
    path = filedialog.askopenfilename(
        title=PROMPT, filetypes=[('Audio', '*.mp3 *.wav'), ('All files', '*')]
    )
    root.destroy()
    return path or ''


def pick_file() -> str:
    for picker in (pick_with_native_dialog, pick_with_tkinter):
        path = picker()
        if path is not None:
            return path
    # Last resort: no GUI available at all.
    return input(f'{PROMPT}, path to file: ').strip().strip('\'"')


class Command(BaseCommand):
    help = 'Upload a track as a local admin user, picking the file in a dialog.'

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument('path', nargs='?', help='File to upload; opens a picker if left out.')
        parser.add_argument(
            '--user', help='Username to upload as; defaults to the first superuser.'
        )
        parser.add_argument('--title', help="Track title; defaults to the file's name.")

    def handle(self, *args: Any, **options: Any) -> None:
        if not settings.DEBUG:
            raise CommandError('upload_track is a development tool and only runs with DEBUG on.')

        # The values add_arguments() defined; each is None when not given.
        username: str | None = options['user']
        path_option: str | None = options['path']
        title_option: str | None = options['title']

        user = self.get_user(username)

        chosen = path_option or pick_file()
        if not chosen:
            raise CommandError('No file chosen.')
        path = Path(chosen).expanduser()
        if not path.is_file():
            raise CommandError(f'Not a file: {path}')

        title = title_option or path.stem
        self.stdout.write(f'Uploading {path.name} as {user.username}...')

        client = APIClient()
        client.force_authenticate(user)
        with path.open('rb') as audio:
            response = client.post(
                UPLOAD_URL,
                {'title': title, 'file': audio},
                format='multipart',
                # The test client's default host, 'testserver', isn't in ALLOWED_HOSTS.
                # The dev server's address also makes the returned share links
                # point at `python manage.py runserver`.
                HTTP_HOST='127.0.0.1:8000',
            )

        if response.status_code != 201:
            # API errors carry .data; anything Django rejects earlier (a bad host,
            # say) is a plain response with only content.
            detail: object = getattr(response, 'data', None) or response.content[:300]
            if isinstance(detail, dict):  # {'file': ['File must be...']} -> file: File must be...
                detail = '; '.join(
                    f'{field}: {" ".join(str(m) for m in messages)}'
                    if isinstance(messages, list)
                    else f'{field}: {messages}'
                    for field, messages in detail.items()
                )
            raise CommandError(f'Upload refused ({response.status_code}): {detail}')

        track: UploadedTrack = response.data
        self.stdout.write(
            self.style.SUCCESS(
                f'Uploaded "{track["title"]}" ({track["format"]}, '
                f'{track["file_size_bytes"]:,} bytes), uuid {track["uuid"]}.'
            )
        )
        if track['status'] != 'ready':
            self.stdout.write(self.style.WARNING(f'Processing status: {track["status"]}'))
        # Which links appear depends on the user's tier (Basic: preview only).
        self.stdout.write(f'Share links ({user.profile.get_tier_display()} tier):')
        for kind, url in track['links'].items():
            self.stdout.write(f'  {kind:<9} {url}')
        self.stdout.write(
            f'Track list: {LIST_URL}\n'
            f'(needs `python manage.py runserver` running; the list also needs you '
            f"logged in as {user.username}, the share links don't)"
        )

    def get_user(self, username: str | None) -> User:
        if username:
            try:
                return User.objects.get(username=username)
            except User.DoesNotExist:
                raise CommandError(f'No user called {username}.') from None
        # "The admin user as defined during setup": the first superuser created.
        user = User.objects.filter(is_superuser=True).order_by('pk').first()
        if user is None:
            raise CommandError(
                'No admin user yet. Create one with: python manage.py createsuperuser'
            )
        return user
