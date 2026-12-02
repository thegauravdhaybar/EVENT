"""
Subscription rules. Other apps (listings, payments) call these functions.
"""
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from django.db import transaction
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
    example payment verify + webhook in batch 4) cannot overlap.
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


def expire_finished_subscriptions():
    """Mark ACTIVE rows whose end date has passed as EXPIRED. Returns how many."""
    return SupplierSubscription.objects.filter(
        status=SupplierSubscription.Status.ACTIVE,
        expires_at__lte=timezone.now(),
    ).update(status=SupplierSubscription.Status.EXPIRED, updated_at=timezone.now())


def days_left(subscription):
    if subscription is None:
        return 0
    seconds = (subscription.expires_at - timezone.now()).total_seconds()
    return max(int(seconds // 86400), 0)
