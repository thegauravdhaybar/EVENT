"""
notify() is the only function other apps call.

    from notifications.services import notify
    notify(user, kind="lead.new", title="New lead", body="...", data={"lead_id": 5})

It saves the in-app notification now and sends email / push after the
database transaction commits (in a Celery worker when Redis is set, otherwise
straight away in the same process).
"""
import logging

from django.conf import settings
from django.db import transaction

from accounts.models import User

from .models import Notification

logger = logging.getLogger(__name__)


def notify(user, *, kind, title, body="", data=None, email=True, push=True):
    if user is None or not user.is_active:
        return None
    notification = Notification.objects.create(user=user, kind=kind, title=title, body=body, data=data or {})
    schedule_delivery([notification.pk], email=email, push=push)
    return notification


def notify_admins(*, kind, title, body="", data=None):
    """In-app only (admins live in the admin panel)."""
    admins = User.objects.filter(role=User.Role.ADMIN, is_active=True)
    Notification.objects.bulk_create([
        Notification(user=admin, kind=kind, title=title, body=body, data=data or {}) for admin in admins
    ])


def schedule_delivery(notification_ids, *, email=True, push=True):
    from .tasks import deliver_notifications

    email = email and settings.NOTIFICATION_EMAILS
    push = push and bool(settings.FCM_CREDENTIALS_FILE)
    if not notification_ids or not (email or push):
        return

    def send():
        try:
            deliver_notifications.delay(list(notification_ids), email, push)
        except Exception:  # never break the user's request because of email / push
            logger.exception("Could not queue notification delivery")

    transaction.on_commit(send)


def broadcast(*, users, kind, title, body, email=False):
    """Admin announcement to many users. Returns how many got it."""
    notifications = Notification.objects.bulk_create([
        Notification(user=user, kind=kind, title=title, body=body) for user in users
    ])
    ids = [notification.pk for notification in notifications]
    # Send in chunks so one task never handles thousands of emails.
    for start in range(0, len(ids), 200):
        schedule_delivery(ids[start:start + 200], email=email, push=True)
    return len(ids)
