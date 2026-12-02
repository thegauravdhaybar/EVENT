"""
Online payments for supplier plans (Razorpay).

One PaymentOrder = one Razorpay order for one plan. The amount is copied from
the plan on the server when the order is made (never taken from the app).
When the payment is confirmed (verify API or webhook, whichever comes first)
the plan is activated exactly once and an invoice number is given.
"""
from django.db import models


class PaymentOrder(models.Model):
    class Status(models.TextChoices):
        CREATED = "CREATED", "Waiting for payment"
        PAID = "PAID", "Paid"
        FAILED = "FAILED", "Failed"
        EXPIRED = "EXPIRED", "Expired (not paid in time)"

    class ConfirmedBy(models.TextChoices):
        VERIFY = "VERIFY", "App verify call"
        WEBHOOK = "WEBHOOK", "Razorpay webhook"

    supplier = models.ForeignKey("accounts.SupplierProfile", on_delete=models.PROTECT, related_name="payment_orders")
    plan = models.ForeignKey("subscriptions.SubscriptionPlan", on_delete=models.PROTECT, related_name="payment_orders")
    # Plan details at the time of buying (plans can be edited later).
    plan_name = models.CharField(max_length=100)
    duration_months = models.PositiveSmallIntegerField()
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default="INR")

    razorpay_order_id = models.CharField(max_length=64, unique=True)
    razorpay_payment_id = models.CharField(max_length=64, unique=True, null=True, blank=True)
    razorpay_signature = models.CharField(max_length=255, blank=True)

    status = models.CharField(max_length=8, choices=Status.choices, default=Status.CREATED, db_index=True)
    failure_reason = models.TextField(blank=True)
    confirmed_by = models.CharField(max_length=8, choices=ConfirmedBy.choices, blank=True)
    subscription = models.OneToOneField(
        "subscriptions.SupplierSubscription",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="payment",
    )
    invoice_number = models.CharField(max_length=30, unique=True, null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.razorpay_order_id} ({self.status})"

    @property
    def amount_paise(self):
        return int(self.amount * 100)


class WebhookEvent(models.Model):
    """Every Razorpay webhook we accepted. event_id is unique, so a resend is processed only once."""

    event_id = models.CharField(max_length=64, unique=True)
    event = models.CharField(max_length=64)
    payload = models.JSONField(default=dict)
    result = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.event} {self.event_id}"
