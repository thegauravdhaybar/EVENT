from celery import shared_task

from .services import expire_old_leads


@shared_task
def expire_leads_task():
    return expire_old_leads()
