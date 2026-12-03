"""
In-app notifications (the bell icon) and mobile push device tokens.

Every notification is saved here first. Email and push are extra copies sent
straight after the save (no worker needed). If a send fails, the row remembers
it (email_wanted / push_wanted with no *_sent_at) and housekeeping tries again.
"""
from django.conf import settings
from django.db import models


class Notification(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    # What happened, e.g. "lead.new", "payment.success". The app can pick an icon / screen from it.
    kind = models.CharField(max_length=40, db_index=True)
    title = models.CharField(max_length=150)
    body = models.TextField(blank=True)
    # Ids the app needs to open the right screen, e.g. {"lead_id": 12}.
    data = models.JSONField(default=dict, blank=True)
    is_read = models.BooleanField(default=False)
    read_at = models.DateTimeField(null=True, blank=True)
    # Which copies should go out, when they did, and how many times we tried.
    email_wanted = models.BooleanField(default=False)
    push_wanted = models.BooleanField(default=False)
    email_sent_at = models.DateTimeField(null=True, blank=True)
    push_sent_at = models.DateTimeField(null=True, blank=True)
    delivery_attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["user", "is_read", "created_at"])]

    def __str__(self):
        return f"{self.user} - {self.title}"


class DeviceToken(models.Model):
    """Firebase (FCM) token of one phone / browser. One user can have many."""

    class Platform(models.TextChoices):
        ANDROID = "ANDROID", "Android"
        IOS = "IOS", "iOS"
        WEB = "WEB", "Web"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="device_tokens")
    token = models.CharField(max_length=255, unique=True)
    platform = models.CharField(max_length=8, choices=Platform.choices)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user} - {self.platform}"
