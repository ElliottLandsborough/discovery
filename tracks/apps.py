from django.apps import AppConfig


class TracksConfig(AppConfig):
    name = 'tracks'

    def ready(self) -> None:
        # Importing the module connects its signal handlers.
        from . import signals  # noqa: F401
