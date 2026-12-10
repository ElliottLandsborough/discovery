from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Profile


# Every new user gets a Profile (Basic tier by default), however the user was
# created: admin, createsuperuser, the shell or tests. Existing users were
# backfilled by migration 0002_create_missing_profiles.
@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def create_profile(sender, instance, created, **kwargs):
    if created:
        Profile.objects.get_or_create(user=instance)
