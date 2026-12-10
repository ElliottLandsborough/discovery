from django.conf import settings
from django.db import models

class Tier(models.TextChoices):
    BASIC = "basic", "Basic"
    PREMIUM = "premium", "Premium"
    ENTERPRISE = "enterprise", "Enterprise"


class Profile(models.Model):
    indexes = [
        models.Index(fields=["tier"]),
    ]
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile"
    )
    tier = models.CharField(max_length=20, choices=Tier.choices, default=Tier.BASIC)

    def __str__(self):
        return f"{self.user} ({self.get_tier_display()})"