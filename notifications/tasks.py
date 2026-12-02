"""Background work for notifications (runs inline when there is no Redis)."""
import logging

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from .models import Notification
from .push import send_push

logger = logging.getLogger(__name__)


@shared_task
def deliver_notifications(notification_ids, email=True, push=True):
    notifications = Notification.objects.select_related("user").filter(pk__in=notification_ids)
    for notification in notifications:
        if email and notification.user.email and notification.email_sent_at is None:
            try:
                send_mail(
                    notification.title,
                    notification.body or notification.title,
                    settings.DEFAULT_FROM_EMAIL,
                    [notification.user.email],
                )
                notification.email_sent_at = timezone.now()
                notification.save(update_fields=["email_sent_at"])
            except Exception:
                logger.exception("Email failed for notification %s", notification.pk)
        if push and notification.push_sent_at is None:
            try:
                if send_push(notification):
                    notification.push_sent_at = timezone.now()
                    notification.save(update_fields=["push_sent_at"])
            except Exception:
                logger.exception("Push failed for notification %s", notification.pk)
