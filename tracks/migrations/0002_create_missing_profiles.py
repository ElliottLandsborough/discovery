from django.conf import settings
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps


# Signals only fire for new users, so this gives every user that already
# exists a Basic-tier Profile. Safe to run on any database: users that
# already have a profile are skipped.
def create_missing_profiles(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    User = apps.get_model(settings.AUTH_USER_MODEL)
    Profile = apps.get_model("tracks", "Profile")
    users_without_profile = User.objects.filter(profile__isnull=True)
    Profile.objects.bulk_create(Profile(user=user) for user in users_without_profile)


class Migration(migrations.Migration):

    dependencies = [
        ("tracks", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Reversing does nothing: the profiles are kept.
        migrations.RunPython(create_missing_profiles, migrations.RunPython.noop),
    ]
