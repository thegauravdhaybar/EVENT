from celery import shared_task

from .services import expire_customer_decisions, expire_old_leads


@shared_task
def expire_leads_task():
    supplier_expired = expire_old_leads()
    customer_expired = expire_customer_decisions()
    return {"supplier_expired": supplier_expired, "customer_expired": customer_expired}
