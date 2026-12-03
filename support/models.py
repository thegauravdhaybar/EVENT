"""
Help / support tickets.

A customer or a supplier opens a ticket when something goes wrong (payment,
listing, account, a supplier who did not deliver ...). Admin sees every ticket,
replies, assigns it and changes its status. Each ticket is a chat of messages;
a message can have one file (stored through common/storage/s3.py).

Status flow:
    OPEN -> IN_PROGRESS -> WAITING_FOR_USER -> RESOLVED -> CLOSED
    - a user reply on WAITING_FOR_USER / RESOLVED moves it back to OPEN
    - RESOLVED with no new message for SUPPORT_AUTO_CLOSE_DAYS becomes CLOSED
    - CLOSED is final: open a new ticket instead
"""
from django.conf import settings
from django.db import models


class Ticket(models.Model):
    class Category(models.TextChoices):
        PAYMENT = "PAYMENT", "Payment or plan"
        REQUEST = "REQUEST", "Event request"
        DELIVERY = "DELIVERY", "Service not delivered"
        LISTING = "LISTING", "Listing"
        ACCOUNT = "ACCOUNT", "Account or login"
        OTHER = "OTHER", "Other"

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        IN_PROGRESS = "IN_PROGRESS", "In progress"
        WAITING_FOR_USER = "WAITING_FOR_USER", "Waiting for your reply"
        RESOLVED = "RESOLVED", "Resolved"
        CLOSED = "CLOSED", "Closed"

    class Priority(models.TextChoices):
        LOW = "LOW", "Low"
        NORMAL = "NORMAL", "Normal"
        HIGH = "HIGH", "High"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tickets")
    role = models.CharField(max_length=10)  # CUSTOMER / SUPPLIER, copied from the user when opened
    subject = models.CharField(max_length=150)
    category = models.CharField(max_length=10, choices=Category.choices, default=Category.OTHER, db_index=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN, db_index=True)
    priority = models.CharField(max_length=8, choices=Priority.choices, default=Priority.NORMAL)
    # Optional links, so admin can open the related record.
    request = models.ForeignKey(
        "event_requests.EventRequest", on_delete=models.SET_NULL, null=True, blank=True, related_name="tickets"
    )
    review = models.ForeignKey(
        "reviews.Review", on_delete=models.SET_NULL, null=True, blank=True, related_name="tickets"
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="assigned_tickets"
    )
    first_staff_reply_at = models.DateTimeField(null=True, blank=True)
    last_message_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-last_message_at", "-id"]
        indexes = [models.Index(fields=["user", "status"])]

    def __str__(self):
        return f"#{self.pk} {self.subject}"


class TicketMessage(models.Model):
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="messages")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    is_staff = models.BooleanField(default=False)  # True = written by our team (admin)
    text = models.TextField()
    attachment = models.FileField(upload_to="support/", null=True, blank=True)
    attachment_name = models.CharField(max_length=255, blank=True)
    attachment_type = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"Ticket #{self.ticket_id} message {self.pk}"
