"""
notify() is the only function other apps call.

    from notifications.services import notify
    notify(user, kind="lead.new", title="New lead", body="...", data={"lead_id": 5})

It saves the in-app notification, and right after the database transaction
commits it sends the email and the push in the same process. No Redis, Celery
or worker is needed, so nothing is lost if a worker is down.

A failed email or push never breaks the API call. The row keeps
email_wanted / push_wanted with no *_sent_at, and retry_unsent() (run by
housekeeping, see config/housekeeping.py) tries again up to 3 times in 2 days.
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts.models import User

from .models import Notification
from .push import send_push, send_push_to_users

logger = logging.getLogger(__name__)

MAX_DELIVERY_ATTEMPTS = 3
RETRY_WITHIN_HOURS = 48


def notify(user, *, kind, title, body="", data=None, email=True, push=True):
    if user is None or not user.is_active:
        return None
    notification = Notification.objects.create(
        user=user, kind=kind, title=title, body=body, data=data or {},
        email_wanted=email and settings.NOTIFICATION_EMAILS and bool(user.email),
        push_wanted=push,
    )
    deliver_after_commit([notification.pk])
    return notification


def notify_admins(*, kind, title, body="", data=None):
    """In-app + push to every active admin (the admin panel can get web push). No email."""
    admins = User.objects.filter(role=User.Role.ADMIN, is_active=True)
    notifications = Notification.objects.bulk_create([
        Notification(user=admin, kind=kind, title=title, body=body, data=data or {}, push_wanted=True)
        for admin in admins
    ])
    deliver_after_commit([notification.pk for notification in notifications])


def deliver_after_commit(notification_ids):
    """Send email / push once the data is really saved (never for a rolled back change)."""
    if not notification_ids:
        return
    ids = list(notification_ids)
    transaction.on_commit(lambda: deliver(ids))


def deliver(notification_ids):
    """Send the wanted email / push copies of these notifications now. Never raises."""
    push_on = bool(settings.FCM_CREDENTIALS_FILE)
    notifications = Notification.objects.select_related("user").filter(pk__in=notification_ids)
    for notification in notifications:
        needs_email = notification.email_wanted and notification.email_sent_at is None
        needs_push = push_on and notification.push_wanted and notification.push_sent_at is None
        if not (needs_email or needs_push):
            continue
        changed = ["delivery_attempts"]
        notification.delivery_attempts += 1
        if needs_email:
            try:
                send_mail(
                    notification.title,
                    notification.body or notification.title,
                    settings.DEFAULT_FROM_EMAIL,
                    [notification.user.email],
                )
                notification.email_sent_at = timezone.now()
                changed.append("email_sent_at")
            except Exception:
                logger.exception("Email failed for notification %s", notification.pk)
        if needs_push:
            try:
                # 0 devices is not an error: the user has no app installed / logged in.
                send_push(notification)
                notification.push_sent_at = timezone.now()
                changed.append("push_sent_at")
            except Exception:
                logger.exception("Push failed for notification %s", notification.pk)
        notification.save(update_fields=changed)


def retry_unsent(limit=300):
    """Try again for email / push that failed (or were left by a broadcast). Returns how many rows."""
    since = timezone.now() - timedelta(hours=RETRY_WITHIN_HOURS)
    waiting_push = Q(push_wanted=True, push_sent_at__isnull=True) if settings.FCM_CREDENTIALS_FILE else Q(pk__in=[])
    ids = list(
        Notification.objects.filter(created_at__gte=since, delivery_attempts__lt=MAX_DELIVERY_ATTEMPTS)
        .filter(Q(email_wanted=True, email_sent_at__isnull=True) | waiting_push)
        .order_by("created_at")
        .values_list("pk", flat=True)[:limit]
    )
    if ids:
        deliver(ids)
    return len(ids)


def broadcast(*, users, kind, title, body, email=False):
    """
    Admin announcement to many users. Returns how many got it.

    In-app rows are saved at once. Push goes out straight away in groups of
    500 devices (one Firebase call per group). Emails (if asked) go out in
    chunks through retry_unsent(), so one API call never sends thousands of emails.
    """
    users = list(users)
    notifications = Notification.objects.bulk_create([
        Notification(
            user=user, kind=kind, title=title, body=body,
            email_wanted=email and settings.NOTIFICATION_EMAILS and bool(user.email),
            push_wanted=True,
        )
        for user in users
    ])
    ids = [notification.pk for notification in notifications]

    def send():
        try:
            if send_push_to_users([user.pk for user in users], title=title, body=body, data={"kind": kind}) is not None:
                Notification.objects.filter(pk__in=ids).update(push_sent_at=timezone.now())
        except Exception:
            logger.exception("Broadcast push failed")
        if email:
            # The first chunk now; housekeeping sends the rest (retry_unsent).
            deliver(ids[:100])

    transaction.on_commit(send)
    return len(ids)


def delete_notifications(user, *, ids=None, delete_all=False):
    notifications = Notification.objects.filter(user=user)
    if not delete_all:
        notifications = notifications.filter(pk__in=ids or [])
    deleted, _ = notifications.delete()
    return deleted


def unread_count(user):
    return Notification.objects.filter(user=user, is_read=False).count()

