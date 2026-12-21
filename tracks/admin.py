from typing import Any

from django.contrib import admin
from django.contrib.admin.options import InlineModelAdmin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User
from django.http import HttpRequest

from .models import Profile, Track


# Shows the Profile (tier) as a section inside each User's admin page,
# so a user and their tier are edited in one place.
class ProfileInline(admin.StackedInline[Profile, User]):
    model = Profile
    can_delete = False


# Swap Django's built-in User admin for one that includes the Profile inline.
admin.site.unregister(User)


@admin.register(User)
class UserAdmin(BaseUserAdmin[User]):
    inlines = [ProfileInline]

    # The create_profile signal makes the Profile when the user is first saved,
    # so the inline is hidden on the "Add user" page (otherwise it would try to
    # create a second Profile). Set the tier on the next page, after saving.
    def get_inlines(
        self, request: HttpRequest, obj: User | None
    ) -> list[type[InlineModelAdmin[Any, Any]]]:
        if obj is None:
            return []
        return list(super().get_inlines(request, obj))


@admin.register(Track)
class TrackAdmin(admin.ModelAdmin[Track]):
    # Columns on the track list page.
    list_display = ["title", "owner", "format", "duration_seconds", "status", "created_at"]
    # Filter sidebar on the right.
    list_filter = ["status", "format"]
    # Search box; owner__username searches across the relationship to User.
    search_fields = ["title", "slug", "owner__username"]
    # Fetch each track's owner in the same query instead of one query per row.
    list_select_related = ["owner"]
    # Set by the system, not by hand.
    readonly_fields = [
        "id",
        "uuid",
        "file_size_bytes",
        "checksum_sha256",
        "duration_seconds",
        "created_at",
        "updated_at",
    ]
