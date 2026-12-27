"""
Customer event requests (the "package"), supplier leads and connections.

Flow:
  1. Customer builds a DRAFT request with items (Photography x1, Band x1 ...) and submits it.
  2. Admin reviews it, picks matching suppliers per item and sends them LEADS.
  3. Suppliers accept, decline or send a quote.
  4. Admin CONNECTS the customer with a supplier: both now see each other's contact.
  5. Request is CONFIRMED, then COMPLETED after the event.

Request status:
  DRAFT -> SUBMITTED -> UNDER_REVIEW -> SUPPLIERS_CONTACTED -> CONFIRMED -> COMPLETED
  CANCELLED is allowed from every status except COMPLETED.
"""
from django.conf import settings
from django.db import models

from locations.models import pincode_validator


class EventRequest(models.Model):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        SUBMITTED = "SUBMITTED", "Submitted"
        UNDER_REVIEW = "UNDER_REVIEW", "Under review"
        SUPPLIERS_CONTACTED = "SUPPLIERS_CONTACTED", "Suppliers contacted"
        CONFIRMED = "CONFIRMED", "Confirmed"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"

    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="event_requests",
    )
    event_type = models.ForeignKey("events.EventType", on_delete=models.PROTECT, related_name="requests")
    event_date = models.DateField()
    city = models.ForeignKey("locations.City", on_delete=models.PROTECT, related_name="requests")
    # Batch 11: optional kind of venue (Banquet hall, Lawn...), from the admin-managed master.
    venue_type = models.ForeignKey(
        "events.VenueType", on_delete=models.PROTECT, null=True, blank=True, related_name="requests"
    )
    venue = models.CharField(max_length=255, blank=True)  # place name, e.g. "Royal Banquet Hall"
    venue_address = models.CharField(max_length=500, blank=True)  # street / area
    landmark = models.CharField(max_length=150, blank=True)
    venue_pincode = models.CharField(max_length=6, blank=True, validators=[pincode_validator])  # required at submit
    guest_count = models.PositiveIntegerField(default=0)
    budget = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_requests",
    )
    cancel_reason = models.TextField(blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    first_response_at = models.DateTimeField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    # Customer acknowledgement of sequential supplier contact before submission.
    sequential_acknowledged = models.BooleanField(default=False)
    sequential_acknowledged_at = models.DateTimeField(null=True, blank=True)
    # First event order is free; subsequent event orders require a Rs 100 fee.
    submission_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    is_fee_paid = models.BooleanField(default=False)
    # When the customer was asked to review (sent once, after COMPLETED).
    review_requested_at = models.DateTimeField(null=True, blank=True)
    selected_package_services = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "event_date"]),
        ]

    def __str__(self):
        return f"Request #{self.pk} ({self.status})"


class EventRequestItem(models.Model):
    """One service the customer needs, e.g. Photography x 1."""

    class SelectionStatus(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SEARCHING = "SEARCHING", "Searching"
        WAITING_CUSTOMER = "WAITING_CUSTOMER", "Waiting for customer"
        CONFIRMED = "CONFIRMED", "Confirmed"
        EXHAUSTED = "EXHAUSTED", "Exhausted"
        CANCELLED = "CANCELLED", "Cancelled"

    request = models.ForeignKey(EventRequest, on_delete=models.CASCADE, related_name="items")
    category = models.ForeignKey("events.Category", on_delete=models.PROTECT, related_name="request_items")
    # Deprecated: kept for backward compatibility; new workflow uses supplier_preferences.
    preferred_listing = models.ForeignKey(
        "listings.Listing",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    selection_status = models.CharField(
        max_length=20, choices=SelectionStatus.choices, default=SelectionStatus.PENDING, db_index=True
    )
    current_preference_priority = models.PositiveIntegerField(null=True, blank=True)
    confirmed_lead = models.ForeignKey(
        "Lead",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    quantity = models.PositiveIntegerField(default=1)
    notes = models.TextField(blank=True)
    selected_package_services = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.category} x {self.quantity}"


class EventRequestItemSupplierPreference(models.Model):
    """Ordered supplier preference for one service item."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        CONTACTED = "CONTACTED", "Contacted"
        ACCEPTED = "ACCEPTED", "Accepted"
        REJECTED = "REJECTED", "Rejected"
        SKIPPED = "SKIPPED", "Skipped"
        EXPIRED = "EXPIRED", "Expired"

    request_item = models.ForeignKey(
        EventRequestItem, on_delete=models.CASCADE, related_name="supplier_preferences"
    )
    listing = models.ForeignKey("listings.Listing", on_delete=models.CASCADE, related_name="+")
    priority = models.PositiveIntegerField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    selected_package_services = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["priority", "id"]
        constraints = [
            models.UniqueConstraint(fields=["request_item", "listing"], name="unique_listing_per_request_item"),
            models.UniqueConstraint(fields=["request_item", "priority"], name="unique_priority_per_request_item"),
        ]

    def __str__(self):
        return f"Item #{self.request_item_id} P{self.priority}: Listing #{self.listing_id} ({self.status})"


class RequestStatusHistory(models.Model):
    """Timeline shown to the customer and admin."""

    request = models.ForeignKey(EventRequest, on_delete=models.CASCADE, related_name="history")
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20)
    note = models.TextField(blank=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
    )
    selected_package_services = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]


class RequestNote(models.Model):
    """Internal admin note. Never shown to customers or suppliers."""

    request = models.ForeignKey(EventRequest, on_delete=models.CASCADE, related_name="admin_notes")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    text = models.TextField()
    selected_package_services = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class Lead(models.Model):
    """A request item sent by admin to one supplier."""

    class Status(models.TextChoices):
        SENT = "SENT", "Sent"
        VIEWED = "VIEWED", "Viewed"
        ACCEPTED = "ACCEPTED", "Accepted"
        DECLINED = "DECLINED", "Declined"
        QUOTED = "QUOTED", "Quoted"
        EXPIRED = "EXPIRED", "Expired"
        CANCELLED = "CANCELLED", "Cancelled"

    class CustomerDecisionStatus(models.TextChoices):
        NONE = "NONE", "None"
        PENDING = "PENDING", "Pending"
        ACCEPTED = "ACCEPTED", "Accepted"
        REJECTED = "REJECTED", "Rejected"
        EXPIRED = "EXPIRED", "Expired"

    request_item = models.ForeignKey(EventRequestItem, on_delete=models.CASCADE, related_name="leads")
    supplier = models.ForeignKey("accounts.SupplierProfile", on_delete=models.CASCADE, related_name="leads")
    listing = models.ForeignKey("listings.Listing", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.SENT, db_index=True)
    customer_decision_status = models.CharField(
        max_length=20, choices=CustomerDecisionStatus.choices, default=CustomerDecisionStatus.NONE, db_index=True
    )
    customer_decision_deadline = models.DateTimeField(null=True, blank=True)
    customer_decided_at = models.DateTimeField(null=True, blank=True)
    customer_rejection_reason = models.TextField(blank=True)
    admin_message = models.TextField(blank=True)
    supplier_message = models.TextField(blank=True)
    quoted_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    decline_reason = models.TextField(blank=True)
    expires_at = models.DateTimeField()
    viewed_at = models.DateTimeField(null=True, blank=True)
    responded_at = models.DateTimeField(null=True, blank=True)
    sent_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    selected_package_services = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["request_item", "supplier"], name="one_lead_per_item_and_supplier"),
        ]

    def __str__(self):
        return f"Lead #{self.pk} ({self.status})"


class Connection(models.Model):
    """Admin joined a customer and a supplier for one item. Contact details are now shared."""

    request = models.ForeignKey(EventRequest, on_delete=models.CASCADE, related_name="connections")
    request_item = models.ForeignKey(EventRequestItem, on_delete=models.CASCADE, related_name="connections")
    supplier = models.ForeignKey("accounts.SupplierProfile", on_delete=models.CASCADE, related_name="connections")
    lead = models.OneToOneField(Lead, on_delete=models.SET_NULL, null=True, blank=True, related_name="connection")
    agreed_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    # Optional, only for reports. No payout system.
    platform_fee = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    connected_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    connected_at = models.DateTimeField(auto_now_add=True)
    job_done_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["connected_at"]
        constraints = [
            models.UniqueConstraint(fields=["request_item", "supplier"], name="one_connection_per_item_and_supplier"),
        ]
