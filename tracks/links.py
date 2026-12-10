"""Shareable links to a track's files, and which links each account tier gets.

The tier belongs to the musician who uploaded the track. It decides which of
their track's files they can share: anyone they send a link to can play it,
without an account.

A link is /listen/<token>/, where the token is signed with SECRET_KEY and names
both the track and which of its files it is for. So links can't be guessed, and
a preview link can't be edited into a stream link: changing any character of
the token breaks the signature.
"""

from django.core import signing
from django.urls import reverse

from .models import Tier

# Which of a track's files each kind of link serves.
PREVIEW = 'preview'
STREAM = 'stream'
ORIGINAL = 'original'

# What each tier gets (from the brief):
#   Basic:      the preview clip.
#   Premium:    the preview, the full-length 128 kbps MP3, and the original upload.
#   Enterprise: everything Premium gets (plus expiring links, not built yet).
FILES_BY_TIER = {
    Tier.BASIC: (PREVIEW,),
    Tier.PREMIUM: (PREVIEW, STREAM, ORIGINAL),
    Tier.ENTERPRISE: (PREVIEW, STREAM, ORIGINAL),
}

# Keeps these signatures separate from anything else Django signs with the same
# SECRET_KEY (sessions, password resets): a token from elsewhere won't work here.
SIGNING_SALT = 'tracks.listen'


# A plain Signer, not signing.dumps(): dumps() adds the current time to every
# token, so the same file would get a different link on every page load. These
# links don't expire, so they don't need a timestamp, and the same track and file
# always give the same link. (Expiring links would use TimestampSigner, whose
# timestamp is what lets it check max_age.)
SIGNER = signing.Signer(salt=SIGNING_SALT)


def make_token(track, kind):
    # The public UUID, not the integer id: tokens are readable, and an integer
    # would tell anyone roughly how many tracks exist.
    return SIGNER.sign_object({'track': str(track.uuid), 'file': kind})


def read_token(token):
    """Return (track_uuid, kind). Raises signing.BadSignature if the token was altered."""
    data = SIGNER.unsign_object(token)
    return data['track'], data['file']


def file_field(track, kind):
    """The FieldFile for one kind of link. Empty until the file exists."""
    return {
        PREVIEW: track.preview_file,
        STREAM: track.stream_file,
        ORIGINAL: track.original_file,
    }[kind]


def tier_allows(tier, kind):
    return kind in FILES_BY_TIER.get(tier, ())


def links_for(track, tier, request):
    """The absolute links this tier gets for this track, e.g. {'preview': 'http://...'}.

    Files that don't exist yet (processing still pending, or failed) are left out.
    """
    return {
        kind: request.build_absolute_uri(reverse('listen', args=[make_token(track, kind)]))
        for kind in FILES_BY_TIER.get(tier, ())
        if file_field(track, kind)
    }
