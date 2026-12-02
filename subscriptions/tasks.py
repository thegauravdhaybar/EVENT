"""Scheduled jobs (Celery beat when Redis is set; otherwise run the management commands)."""
from celery import shared_task

from .services import expire_finished_subscriptions, send_renewal_reminders


@shared_task
def expire_subscriptions_task():
    return expire_finished_subscriptions()


@shared_task
def send_subscription_reminders_task():
    return send_renewal_reminders()
