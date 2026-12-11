from typing import Any

from django.conf import settings
from django.contrib.auth.models import User
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Profile


# Every new user gets a Profile (Basic tier by default), however the user was
# created: admin, createsuperuser, the shell or tests. Existing users were
# backfilled by migration 0002_create_missing_profiles.
@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def create_profile(sender: type[User], instance: User, created: bool, **kwargs: Any) -> None:
    if created:
        Profile.objects.get_or_create(user=instance)
