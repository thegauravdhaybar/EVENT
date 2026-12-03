"""
Payment rules. The important one: mark_paid() activates the plan exactly once,
even if the app's verify call and Razorpay's webhook arrive at the same moment
(the order row is locked with select_for_update).
"""
import logging
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from notifications.services import notify
from subscriptions.models import SupplierSubscription
from subscriptions.services import activate_subscription

from . import razorpay
from .models import PaymentOrder

logger = logging.getLogger(__name__)


def create_order(*, supplier, plan):
    """Make a Razorpay order for this plan. The amount comes from the plan, never from the app."""
    amount = plan.price
    order_data = razorpay.create_order(
        amount_paise=int(amount * 100),
        currency=settings.PAYMENT_CURRENCY,
        receipt=f"sup{supplier.pk}-plan{plan.pk}-{int(timezone.now().timestamp())}",
        notes={"supplier_id": str(supplier.pk), "plan_id": str(plan.pk)},
    )
    return PaymentOrder.objects.create(
        supplier=supplier,
        plan=plan,
        plan_name=plan.name,
        duration_months=plan.duration_months,
        amount=amount,
        currency=settings.PAYMENT_CURRENCY,
        razorpay_order_id=order_data["id"],
    )


def mark_paid(*, razorpay_order_id, razorpay_payment_id, signature="", confirmed_by, amount_paise=None):
    """
    Activate the plan for a paid order. Safe to call many times:
    returns (order, True) the first time, (order, False) when it was already paid.
    Returns (None, False) for an order we do not know.
    """
    with transaction.atomic():
        order = (
            PaymentOrder.objects.select_for_update()
            .select_related("supplier__user", "plan")
            .filter(razorpay_order_id=razorpay_order_id)
            .first()
        )
        if order is None:
            return None, False
        if order.status == PaymentOrder.Status.PAID:
            return order, False
        if amount_paise is not None and amount_paise != order.amount_paise:
            logger.error("Amount mismatch for %s: got %s, expected %s", razorpay_order_id, amount_paise, order.amount_paise)
            return order, False

        subscription = activate_subscription(
            supplier=order.supplier,
            plan=order.plan,
            source=SupplierSubscription.Source.PAYMENT,
            note=f"Razorpay payment {razorpay_payment_id}",
        )
        # Keep what was really paid and bought, even if the plan was edited after the order.
        subscription.price_paid = order.amount
        subscription.expires_at = subscription.starts_at + relativedelta(months=order.duration_months)
        subscription.save(update_fields=["price_paid", "expires_at", "updated_at"])

        now = timezone.now()
        order.status = PaymentOrder.Status.PAID
        order.razorpay_payment_id = razorpay_payment_id
        order.razorpay_signature = signature
        order.confirmed_by = confirmed_by
        order.subscription = subscription
        order.paid_at = now
        order.failure_reason = ""
        order.invoice_number = f"INV-{now:%Y%m}-{order.pk:06d}"
        order.save()

    notify(
        order.supplier.user,
        kind="payment.success",
        title="Payment received",
        body=(
            f"Thank you! Rs {order.amount} received for the {order.plan_name} plan. "
            f"Invoice {order.invoice_number}. Your plan runs until "
            f"{timezone.localtime(subscription.expires_at):%d %b %Y}."
        ),
        data={"payment_id": order.pk, "subscription_id": subscription.pk},
    )
    return order, True


def mark_failed(*, razorpay_order_id, reason):
    """A failed try. The supplier can still pay the same order again, so only CREATED orders change."""
    return PaymentOrder.objects.filter(
        razorpay_order_id=razorpay_order_id, status=PaymentOrder.Status.CREATED
    ).update(status=PaymentOrder.Status.FAILED, failure_reason=reason[:1000], updated_at=timezone.now())


def expire_old_orders():
    """Unpaid orders older than PAYMENT_ORDER_EXPIRY_HOURS become EXPIRED. Returns how many."""
    cutoff = timezone.now() - timedelta(hours=settings.PAYMENT_ORDER_EXPIRY_HOURS)
    return PaymentOrder.objects.filter(
        status__in=(PaymentOrder.Status.CREATED, PaymentOrder.Status.FAILED), created_at__lt=cutoff
    ).update(status=PaymentOrder.Status.EXPIRED, updated_at=timezone.now())


def invoice_data(order):
    supplier = order.supplier
    subscription = order.subscription
    return {
        "invoice_number": order.invoice_number,
        "invoice_date": timezone.localtime(order.paid_at).date(),
        "seller": {
            "name": settings.INVOICE_COMPANY_NAME,
            "address": settings.INVOICE_COMPANY_ADDRESS,
            "gstin": settings.INVOICE_GSTIN,
        },
        "buyer": {
            "business_name": supplier.business_name,
            "owner_name": supplier.owner_name,
            "address": supplier.address,
            "city": supplier.city.name if supplier.city else "",
            "state": supplier.city.state.name if supplier.city else "",
            "state_code": supplier.city.state.gst_code if supplier.city else "",  # GST place of supply
            "pincode": supplier.pincode,
            "email": supplier.user.email,
            "phone": supplier.user.phone,
        },
        "item": {
            "description": f"{order.plan_name} plan ({order.duration_months} month(s))",
            "period_from": subscription.starts_at if subscription else None,
            "period_to": subscription.expires_at if subscription else None,
        },
        "amount": str(order.amount),
        "currency": order.currency,
        "note": "Amount includes all taxes.",
        "razorpay_payment_id": order.razorpay_payment_id,
        "paid_at": order.paid_at,
    }
