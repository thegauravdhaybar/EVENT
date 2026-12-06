"""
Housekeeping: time-based work WITHOUT Redis, Celery, cron or any worker.

Why: a worker can crash or never be started. The app must stay correct anyway.

How it stays correct:
1. Rules are checked when data is read. A lead past expires_at cannot be
   answered, a plan past expires_at does not count as active, and a request
   whose event date has passed is closed the moment someone opens it.
2. The saved status is brought up to date by the jobs below. They run:
   - from HousekeepingMiddleware: at most once every HOUSEKEEPING_MINUTES
     (default 10), piggy-backed on a normal API request, or
   - for one user when that user opens the app (bell / dashboard), or
   - from `python manage.py run_housekeeping` (cron / Task Scheduler), or
   - from Celery beat if you run it.
   All of these are optional extras. Every job is safe to run many times and
   at the same moment in two processes (conditional updates + unique rows).

Each job handles a limited number of rows per run, so one request never gets slow.
"""
import logging

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

LAST_RUN_KEY = "housekeeping:last-run"
USER_KEY = "housekeeping:user:{}"
USER_EVERY_SECONDS = 300


def _jobs():
    from event_requests.services import close_past_requests, expire_old_leads
    from notifications.services import retry_unsent
    from payments.services import expire_old_orders
    from subscriptions.services import expire_finished_subscriptions, send_renewal_reminders
    from support.services import auto_close_resolved_tickets

    return [
        ("expire_leads", expire_old_leads),
        ("expire_subscriptions", expire_finished_subscriptions),
        ("subscription_reminders", send_renewal_reminders),
        ("expire_payment_orders", expire_old_orders),
        ("close_past_requests", close_past_requests),
        ("close_resolved_tickets", auto_close_resolved_tickets),
        ("retry_notifications", retry_unsent),
    ]


def run_all():
    """Run every job once. One failing job never stops the others. Returns {job: result}."""
    results = {}
    for name, job in _jobs():
        try:
            results[name] = job()
        except Exception:  # never break the request that triggered housekeeping
            logger.exception("Housekeeping job %s failed", name)
            results[name] = "error"
    return results


def run_for_user(user):
    """
    Bring one user's own data up to date (called when they open the app).
    At most once every 5 minutes per user.
    """
    if user is None or not user.is_authenticated:
        return
    if not cache.add(USER_KEY.format(user.pk), 1, timeout=USER_EVERY_SECONDS):
        return
    try:
        if user.role == "SUPPLIER":
            from accounts.models import SupplierProfile
            from subscriptions.services import expire_finished_subscriptions, send_renewal_reminders

            profile = SupplierProfile.objects.filter(user=user).first()
            if profile:
                expire_finished_subscriptions(supplier=profile)
                send_renewal_reminders(supplier=profile)
        if user.role in ("CUSTOMER", "SUPPLIER"):  # a supplier is also a customer
            from event_requests.services import close_past_requests

            close_past_requests(customer=user)
    except Exception:
        logger.exception("Housekeeping for user %s failed", user.pk)


class HousekeepingMiddleware:
    """Runs run_all() after a request, at most once every HOUSEKEEPING_MINUTES (0 = off)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        minutes = settings.HOUSEKEEPING_MINUTES
        if minutes and cache.add(LAST_RUN_KEY, 1, timeout=minutes * 60):
            run_all()
        return response
