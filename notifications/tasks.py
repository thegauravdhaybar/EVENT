"""
Optional Celery wrapper. Nothing needs it: notify() sends email / push straight
away. It is kept so an existing Celery setup can still call it.
"""
from celery import shared_task

from .services import deliver


@shared_task
def deliver_notifications(notification_ids, email=True, push=True):
    deliver(notification_ids)
