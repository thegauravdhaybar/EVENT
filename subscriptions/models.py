"""
Supplier subscriptions.

A supplier needs an ACTIVE subscription to publish listings. Each purchase or
manual activation is one SupplierSubscription row. Buying again while a plan
is running adds the new period after the current expiry date.
"""
from django.conf import settings
from django.db import models


class SubscriptionPlan(models.Model):
    class Duration(models.IntegerChoices):
        ONE_MONTH = 1, "1 month"
        THREE_MONTHS = 3, "3 months"
        SIX_MONTHS = 6, "6 months"
        TWELVE_MONTHS = 12, "12 months"

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    duration_months = models.PositiveSmallIntegerField(choices=Duration.choices)
    # Price in rupees. payments/ converts it to paise for Razorpay.
    price = models.DecimalField(max_digits=10, decimal_places=2)
    max_active_listings = models.PositiveIntegerField(default=5)
    is_featured = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "price"]

    def __str__(self):
        return self.name


class SupplierSubscription(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"        # not used now: online payments create ACTIVE rows when paid
        ACTIVE = "ACTIVE", "Active"
        EXPIRED = "EXPIRED", "Expired"
        CANCELLED = "CANCELLED", "Cancelled"

    class Source(models.TextChoices):
        PAYMENT = "PAYMENT", "Online payment"
        MANUAL = "MANUAL", "Added by admin"

    supplier = models.ForeignKey(
        "accounts.SupplierProfile",
        on_delete=models.CASCADE,
        related_name="subscriptions",
    )
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT, related_name="subscriptions")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    source = models.CharField(max_length=10, choices=Source.choices)
    starts_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    # Copied from the plan when bought, so later plan edits do not change history.
    price_paid = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    max_active_listings = models.PositiveIntegerField(default=0)
    note = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["supplier", "status", "expires_at"]),
        ]

    def __str__(self):
        return f"{self.supplier} - {self.plan} ({self.status})"


class SubscriptionReminder(models.Model):
    """Which 'your plan ends in N days' reminders were sent, so each is sent once."""

    subscription = models.ForeignKey(SupplierSubscription, on_delete=models.CASCADE, related_name="reminders")
    days_before = models.PositiveSmallIntegerField()
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["subscription", "days_before"], name="one_reminder_per_day_mark"),
        ]
