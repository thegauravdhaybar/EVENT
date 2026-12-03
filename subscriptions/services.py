"""
Subscription rules. Other apps (listings, payments) call these functions.
"""
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import SupplierProfile

from .models import SupplierSubscription


def active_subscriptions(now=None):
    """Subscriptions running right now (ACTIVE and inside their dates)."""
    now = now or timezone.now()
    return SupplierSubscription.objects.filter(
        status=SupplierSubscription.Status.ACTIVE,
        starts_at__lte=now,
        expires_at__gt=now,
    )


def get_current_subscription(supplier):
    """The subscription running now for this supplier, or None."""
    return (
        active_subscriptions()
        .filter(supplier=supplier)
        .select_related("plan")
        .order_by("-expires_at")
        .first()
    )


def get_upcoming_subscriptions(supplier):
    """Paid periods that start after the current one ends."""
    return (
        SupplierSubscription.objects.filter(
            supplier=supplier,
            status=SupplierSubscription.Status.ACTIVE,
            starts_at__gt=timezone.now(),
        )
        .select_related("plan")
        .order_by("starts_at")
    )


def activate_subscription(*, supplier, plan, source, created_by=None, note="", subscription=None):
    """
    Turn on a plan for a supplier. If a plan is already running, the new
    period starts when the last one ends (renewal adds time, never loses it).

    The supplier row is locked so two activations at the same moment (for
    example payment verify + webhook at the same moment) cannot overlap.
    """
    with transaction.atomic():
        SupplierProfile.objects.select_for_update().get(pk=supplier.pk)

        now = timezone.now()
        last_end = (
            SupplierSubscription.objects.filter(
                supplier=supplier,
                status=SupplierSubscription.Status.ACTIVE,
                expires_at__gt=now,
            )
            .order_by("-expires_at")
            .values_list("expires_at", flat=True)
            .first()
        )
        starts_at = max(now, last_end) if last_end else now

        if subscription is None:
            subscription = SupplierSubscription(supplier=supplier, plan=plan, source=source)
        subscription.status = SupplierSubscription.Status.ACTIVE
        subscription.starts_at = starts_at
        subscription.expires_at = starts_at + relativedelta(months=plan.duration_months)
        subscription.price_paid = plan.price
        subscription.max_active_listings = plan.max_active_listings
        subscription.note = note
        subscription.created_by = created_by
        subscription.save()
        return subscription


def extend_subscription(subscription, days):
    subscription.expires_at = subscription.expires_at + timedelta(days=days)
    subscription.save(update_fields=["expires_at", "updated_at"])
    return subscription


def cancel_subscription(subscription, reason=""):
    subscription.status = SupplierSubscription.Status.CANCELLED
    subscription.note = reason
    subscription.save(update_fields=["status", "note", "updated_at"])
    return subscription


def expire_finished_subscriptions(supplier=None, limit=500):
    """
    Mark ACTIVE rows whose end date has passed as EXPIRED and tell the supplier
    (unless a renewal already continues it). Returns how many.

    Safe to run at the same moment in two processes: each row is changed with a
    conditional update, and only the process that changed it sends the notification.
    Access never waits for this: active_subscriptions() already ignores ended plans.
    """
    from notifications.services import notify

    now = timezone.now()
    finished = SupplierSubscription.objects.filter(status=SupplierSubscription.Status.ACTIVE, expires_at__lte=now)
    if supplier is not None:
        finished = finished.filter(supplier=supplier)
    count = 0
    for subscription in finished.select_related("supplier__user", "plan")[:limit]:
        changed = SupplierSubscription.objects.filter(
            pk=subscription.pk, status=SupplierSubscription.Status.ACTIVE
        ).update(status=SupplierSubscription.Status.EXPIRED, updated_at=now)
        if not changed:
            continue  # another process did it
        count += 1
        if get_current_subscription(subscription.supplier) is None:
            notify(
                subscription.supplier.user,
                kind="subscription.expired",
                title="Your plan has ended",
                body=f"Your {subscription.plan.name} plan has ended and your listings are hidden. "
                     "Renew to show them again.",
                data={"subscription_id": subscription.pk},
            )
    return count


def send_renewal_reminders(supplier=None):
    """
    Remind suppliers whose plan ends soon (SUBSCRIPTION_REMINDER_DAYS, e.g. 7, 3, 1)
    and who have not renewed. Each reminder is sent once. Returns how many were sent.

    Runs from housekeeping, and for one supplier when they open the app
    (supplier=...), so reminders arrive even if no scheduled job ever runs.
    """
    from django.conf import settings

    from notifications.services import notify

    from .models import SubscriptionReminder

    marks = sorted(settings.SUBSCRIPTION_REMINDER_DAYS)  # e.g. [1, 3, 7]
    if not marks:
        return 0
    now = timezone.now()
    sent = 0
    ending_soon = active_subscriptions(now).filter(expires_at__lte=now + timedelta(days=marks[-1]))
    if supplier is not None:
        ending_soon = ending_soon.filter(supplier=supplier)
    for subscription in ending_soon.select_related("supplier__user", "plan"):
        renewed = SupplierSubscription.objects.filter(
            supplier=subscription.supplier,
            status=SupplierSubscription.Status.ACTIVE,
            expires_at__gt=subscription.expires_at,
        ).exists()
        if renewed:
            continue

        # The smallest mark we are inside, e.g. 2.5 days left -> the "3 days" reminder.
        seconds_left = (subscription.expires_at - now).total_seconds()
        mark = next(day for day in marks if seconds_left <= day * 86400)
        already = set(subscription.reminders.values_list("days_before", flat=True))
        if mark in already:
            continue
        # Claim this mark first. The unique constraint means that if two processes
        # run at the same moment, only one of them sends the reminder.
        try:
            with transaction.atomic():
                SubscriptionReminder.objects.create(subscription=subscription, days_before=mark)
        except IntegrityError:
            continue
        # Also mark the bigger ones as done, so a late job never sends 7 after 3.
        SubscriptionReminder.objects.bulk_create(
            [SubscriptionReminder(subscription=subscription, days_before=day) for day in marks
             if day > mark and day not in already],
            ignore_conflicts=True,
        )
        days = max(int(seconds_left // 86400), 0)
        when = "today" if days == 0 else f"in {days} day(s)"
        notify(
            subscription.supplier.user,
            kind="subscription.reminder",
            title="Your plan ends soon",
            body=f"Your {subscription.plan.name} plan ends {when} "
                 f"({timezone.localtime(subscription.expires_at):%d %b %Y}). Renew now to keep your listings live.",
            data={"subscription_id": subscription.pk, "days_left": days},
        )
        sent += 1
    return sent


def days_left(subscription):
    if subscription is None:
        return 0
    seconds = (subscription.expires_at - timezone.now()).total_seconds()
    return max(int(seconds // 86400), 0)
