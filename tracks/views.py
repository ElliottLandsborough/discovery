from rest_framework import mixins, viewsets
from rest_framework.parsers import FormParser, MultiPartParser

from .models import Track
from .serializers import TrackUploadSerializer


class TrackViewSet(mixins.CreateModelMixin, viewsets.GenericViewSet):
    """POST /api/tracks/ uploads a track (multipart form: title, file)."""

    serializer_class = TrackUploadSerializer
    parser_classes = [MultiPartParser, FormParser]

    def get_queryset(self):
        # Users only ever see their own tracks.
        return Track.objects.filter(owner=self.request.user)

    def perform_create(self, serializer):
        # The owner is whoever is logged in, never a value from the request.
        serializer.save(owner=self.request.user)
