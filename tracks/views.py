from pathlib import Path

from django.core import signing
from django.db.models import QuerySet
from django.http import FileResponse, Http404, HttpRequest
from django.shortcuts import get_object_or_404
from django.utils.text import slugify
from rest_framework import mixins, viewsets
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.serializers import BaseSerializer

from .audio import process_track
from .links import ORIGINAL, file_field, read_token, tier_allows
from .models import Track
from .requests import authenticated_user
from .serializers import TrackSerializer


class TrackViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, viewsets.GenericViewSet[Track]):
    """
    GET  /api/tracks/  lists your tracks, newest first, in pages.
    POST /api/tracks/  uploads a track (multipart form: title, file).
    """

    serializer_class = TrackSerializer
    parser_classes = [MultiPartParser, FormParser]

    def get_queryset(self) -> QuerySet[Track]:
        # Users only ever see their own tracks. Newest first comes from Track.Meta.ordering,
        # which the (owner, -created_at) index covers.
        return Track.objects.filter(owner=authenticated_user(self.request))

    def perform_create(self, serializer: BaseSerializer[Track]) -> None:
        # The owner is whoever is logged in, never a value from the request.
        track = serializer.save(owner=authenticated_user(self.request))
        # Runs during the request for now. With bigger files this would be queued
        # for a background worker instead, and the response would say 'pending'.
        process_track(track.id)
        # process_track loads and saves its own copy of the track; reload this
        # one so the response shows the duration and status it just set.
        track.refresh_from_db()


def listen(request: HttpRequest, token: str) -> FileResponse:
    """GET /listen/<token>/ serves one of a track's files to anyone holding the link.

    Deliberately public: no login, because links are for sharing. A plain Django
    view, so DRF's IsAuthenticated default doesn't apply. Access depends on:
      - the token's signature (it can't be guessed or edited), and
      - the owner's tier *now*: if they downgrade, links their new tier doesn't
        include stop working straight away.
    Every refusal is a 404, not a 403, so a stranger can't tell a bad token from
    a real track they aren't allowed to hear.
    """
    try:
        track_uuid, kind = read_token(token)
    except signing.BadSignature:
        raise Http404 from None

    track = get_object_or_404(Track.objects.select_related('owner__profile'), uuid=track_uuid)
    if not tier_allows(track.owner.profile.tier, kind):
        raise Http404
    stored = file_field(track, kind)
    if not stored.name:  # e.g. processing hasn't made the preview yet
        raise Http404

    # The name a browser uses if the listener saves the file. Built from the
    # title (slugified, so nothing odd ends up in the header), or for the
    # original, the name it was uploaded with.
    extension = Path(stored.name).suffix
    if kind == ORIGINAL:
        download_name = track.original_filename
    else:
        download_name = f'{slugify(track.title) or "track"}-{kind}{extension}'

    # FileResponse streams the file in chunks rather than loading it all into
    # memory, and sets Content-Type from the extension (.mp3 -> audio/mpeg).
    # Known gap: it doesn't support HTTP range requests, which Safari needs to
    # seek or sometimes play audio. In production, nginx or S3 would serve the
    # bytes (and handle ranges) after this view has checked access.
    return FileResponse(stored.open('rb'), filename=download_name)
