from celery import shared_task

from .services import expire_old_orders


@shared_task
def expire_old_orders_task():
    return expire_old_orders()
