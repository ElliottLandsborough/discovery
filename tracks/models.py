import uuid

from django.conf import settings
from django.db import models


class Tier(models.TextChoices):
    BASIC = "basic", "Basic"
    PREMIUM = "premium", "Premium"
    ENTERPRISE = "enterprise", "Enterprise"


class Profile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile"
    )
    tier = models.CharField(max_length=20, choices=Tier.choices, default=Tier.BASIC)

    def __str__(self) -> str:
        return f"{self.user} ({self.get_tier_display()})"


class AudioFormat(models.TextChoices):
    MP3 = "mp3", "MP3"
    WAV = "wav", "WAV"


class ProcessingStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    READY = "ready", "Ready"
    FAILED = "failed", "Failed"


# Every file for a track lives in one folder, so deleting a track is one folder:
#   tracks/<owner id>/<track uuid>/original.wav, preview.mp3, stream.mp3
# The user's filename never touches the disk path. The folder uses the track's
# UUID, not its id: the original is saved before the row is inserted, so the
# integer id doesn't exist yet. The UUID is random, so paths can't be guessed,
# but that's a second layer only: files are never served directly, and access
# is checked by the API.
def track_folder(instance: "Track") -> str:
    return f"tracks/{instance.owner_id}/{instance.uuid}"


# format must be set before saving.
def upload_path(instance: "Track", filename: str) -> str:
    return f"{track_folder(instance)}/original.{instance.format}"


# For the processed files, filename is chosen by our processing code, never by the
# user (e.g. "preview.mp3"), so its extension matches what was actually written.
def preview_path(instance: "Track", filename: str) -> str:
    return f"{track_folder(instance)}/{filename}"


def stream_path(instance: "Track", filename: str) -> str:
    return f"{track_folder(instance)}/{filename}"


class Track(models.Model):
    # The primary key is Django's default: an auto-incrementing integer `id`.
    # Every relationship and internal lookup uses it, so when something goes wrong
    # developers can talk about "track 42" in logs, the admin and the database.
    #
    # The UUID is the track's public identifier: the only one that leaves the
    # server (API responses, share-link tokens, file paths). It's random, so
    # outsiders can't count tracks or guess the next one, which they could with
    # 1, 2, 3. The integer id is never exposed.
    #
    # Suggested by claude - we need some sort of unique url for a user to view a track.
    # Most producers I know wouldn't want a uuid, they'd want a public facing
    # slug they can define.
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    # Todo: What characters/words/languages are allowed in track slugs?
    # Unique per owner, not globally: see the constraint in Meta.
    # NULL rather than "" for "no slug" (hence noqa DJ001): the unique constraint
    # treats NULLs as distinct, so an owner can have many tracks without a slug,
    # whereas two "" slugs would collide.
    slug = models.SlugField(max_length=64, blank=True, null=True)  # noqa: DJ001
    # One to-many relationship: a user can have many tracks, but a track has only one owner
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tracks"
    )
    title = models.CharField(max_length=255)

    # What was uploaded
    original_file = models.FileField(upload_to=upload_path)
    original_filename = models.CharField(max_length=255)
    format = models.CharField(max_length=3, choices=AudioFormat.choices)
    file_size_bytes = models.PositiveBigIntegerField()
    # SHA-256 of the original upload, as hex. Recorded at upload, while the file is
    # known to be exactly what the user sent, so later corruption or tampering can
    # be found by re-hashing the stored file and comparing. Blank for tracks
    # uploaded before this field existed.
    checksum_sha256 = models.CharField(max_length=64, blank=True, editable=False)
    duration_seconds = models.FloatField(null=True, blank=True)

    # What processing produces
    preview_file = models.FileField(upload_to=preview_path, null=True, blank=True)
    stream_file = models.FileField(upload_to=stream_path, null=True, blank=True)
    status = models.CharField(
        max_length=10, choices=ProcessingStatus.choices, default=ProcessingStatus.PENDING
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["owner", "-created_at"])]
        constraints = [
            # Two producers can both have an "intro" track; one producer can't have two.
            models.UniqueConstraint(fields=["owner", "slug"], name="unique_slug_per_owner"),
        ]

    def __str__(self) -> str:
        return f"{self.title} ({self.owner})"
