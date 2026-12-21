"""A development-only page listing every track on the system. Not part of the API.

It exists to make the demo easy: upload with `make upload`, then open
http://127.0.0.1:8000/debug/tracks/ to see and play everything in one place.

It is deliberately insecure: no login, and it shows every user's tracks with
working links. It only responds while DEBUG is on, which real deployments must
never have, and returns 404 otherwise.
"""

from django.conf import settings
from django.http import Http404, HttpRequest, HttpResponse
from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString, mark_safe

from .links import links_for
from .models import Track

WARNING = (
    'This page should not really exist. It is insecure: anyone who can reach it '
    'sees every track from every user, with working links, and no login is needed. '
    'It is only here to make the demo easy, and only works while DEBUG is on.'
)


def track_html(track: Track, request: HttpRequest) -> SafeString:
    """One track: its details, then each link the owner's tier allows, with a player."""
    tier = track.owner.profile.tier
    links = links_for(track, tier, request)
    details = format_html(
        '<b>{}</b><br>owner: {} ({})<br>format: {}, duration: {}, status: {}<br>uploaded: {}',
        track.title,
        track.owner.username,
        track.owner.profile.get_tier_display(),
        track.format,
        f'{track.duration_seconds:.2f} s' if track.duration_seconds is not None else 'unknown',
        track.status,
        track.created_at.strftime('%Y-%m-%d %H:%M'),
    )
    players = format_html_join(
        '',
        '<p>{}: <a href="{}">{}</a><br><audio controls preload="none" src="{}"></audio></p>',
        ((kind, url, url, url) for kind, url in links.items()),
    )
    if not links:
        players = mark_safe('<p>No links yet: the files are still being processed.</p>')
    return format_html('<hr><p>{}</p>{}', details, players)


def all_tracks(request: HttpRequest) -> HttpResponse:
    """GET /debug/tracks/: every track, newest first, with links and players."""
    if not settings.DEBUG:
        raise Http404

    # select_related fetches each track's owner and tier in the same query,
    # rather than two extra queries per track.
    tracks = Track.objects.select_related('owner__profile').order_by('-created_at')
    body = format_html_join('', '{}', ((track_html(track, request),) for track in tracks))
    if not tracks:
        # Fixed text with no user data in it, so it's safe to mark as HTML.
        body = mark_safe(
            '<p>No tracks yet. Upload one as a real user first, for example the admin '
            'user: run <code>make upload</code>, then reload this page.</p>'
        )

    # Everything from the database goes through format_html, which escapes it:
    # a track titled <script>...</script> shows as text instead of running.
    page = format_html(
        '<html><body><h1>All tracks (debug)</h1><p><mark>{}</mark></p>{}</body></html>',
        WARNING,
        body,
    )
    return HttpResponse(page)
