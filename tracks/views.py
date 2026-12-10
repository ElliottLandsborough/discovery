from rest_framework import mixins, viewsets
from rest_framework.parsers import FormParser, MultiPartParser

from .audio import process_track
from .models import Track
from .serializers import TrackSerializer


class TrackViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """
    GET  /api/tracks/  lists your tracks, newest first, in pages.
    POST /api/tracks/  uploads a track (multipart form: title, file).
    """

    serializer_class = TrackSerializer
    parser_classes = [MultiPartParser, FormParser]

    def get_queryset(self):
        # Users only ever see their own tracks. Newest first comes from Track.Meta.ordering,
        # which the (owner, -created_at) index covers.
        return Track.objects.filter(owner=self.request.user)

    def perform_create(self, serializer):
        # The owner is whoever is logged in, never a value from the request.
        track = serializer.save(owner=self.request.user)
        # Runs during the request for now. With bigger files this would be queued
        # for a background worker instead, and the response would say 'pending'.
        process_track(track.id)
        # process_track loads and saves its own copy of the track; reload this
        # one so the response shows the duration and status it just set.
        track.refresh_from_db()
