from typing import Any

from django.core.files.uploadedfile import UploadedFile
from rest_framework import serializers

from .audio import detect_format
from .checksums import sha256_of
from .constants import MAX_UPLOAD_BYTES
from .links import LinkKind, links_for
from .models import Track
from .requests import authenticated_user


class TrackSerializer(serializers.ModelSerializer[Track]):
    """A track as the API shows it.

    Uploading accepts a title and an audio file; listing and the upload
    response return the fields below, with the file itself left out.
    """

    file = serializers.FileField(write_only=True)
    # Shareable links to this track's files: which ones depends on the tier.
    links = serializers.SerializerMethodField()

    class Meta:
        model = Track
        fields = [
            'uuid',
            'title',
            'file',
            'original_filename',
            'format',
            'file_size_bytes',
            'checksum_sha256',
            'duration_seconds',
            'status',
            'links',
            'created_at',
        ]
        # Everything except title and file is worked out by the server.
        read_only_fields = [
            'uuid',
            'original_filename',
            'format',
            'file_size_bytes',
            'checksum_sha256',
            'duration_seconds',
            'status',
            'created_at',
        ]

    def get_links(self, track: Track) -> dict[LinkKind, str]:
        # Tracks are only ever shown to their owner, so the requester's tier is
        # the owner's tier. request.user caches its profile after the first track,
        # so a whole page of tracks costs one extra query, not one per track.
        request = self.context['request']
        return links_for(track, authenticated_user(request).profile.tier, request)

    def validate_file(self, uploaded_file: UploadedFile[bytes]) -> UploadedFile[bytes]:
        # size is None only for files whose size can't be known; uploads always have one.
        if (uploaded_file.size or 0) > MAX_UPLOAD_BYTES:
            limit_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
            raise serializers.ValidationError(f'File is too large; the limit is {limit_mb} MB.')
        if detect_format(uploaded_file) is None:
            raise serializers.ValidationError('File must be an MP3 or WAV audio file.')
        return uploaded_file

    def create(self, validated_data: dict[str, Any]) -> Track:
        uploaded_file: UploadedFile[bytes] = validated_data.pop('file')
        audio_format = detect_format(uploaded_file)
        if audio_format is None:  # validate_file has already refused these
            raise serializers.ValidationError({'file': 'File must be an MP3 or WAV audio file.'})
        return Track.objects.create(
            **validated_data,  # title, plus owner passed in by the view
            original_file=uploaded_file,
            # The user's filename is kept for display only; the stored path is generated.
            original_filename=(uploaded_file.name or '')[:255],
            format=audio_format,
            file_size_bytes=uploaded_file.size or 0,
            # Hashed before saving, while the bytes are exactly what the user sent.
            checksum_sha256=sha256_of(uploaded_file),
        )
