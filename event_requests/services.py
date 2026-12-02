"""
Event request rules. Views stay small and call these functions.
"""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import serializers

from listings.services import visible_listings
from notifications.services import notify, notify_admins
from subscriptions.services import get_current_subscription

from .models import Connection, EventRequest, Lead, RequestStatusHistory

Status = EventRequest.Status

# Which status may follow which. Admin uses "change status"; some moves also
# happen automatically (submit, send leads, customer confirm, cancel).
ALLOWED_MOVES = {
    Status.DRAFT: [Status.SUBMITTED, Status.CANCELLED],
    Status.SUBMITTED: [Status.UNDER_REVIEW, Status.SUPPLIERS_CONTACTED, Status.CANCELLED],
    Status.UNDER_REVIEW: [Status.SUPPLIERS_CONTACTED, Status.CANCELLED],
    Status.SUPPLIERS_CONTACTED: [Status.CONFIRMED, Status.CANCELLED],
    Status.CONFIRMED: [Status.COMPLETED, Status.CANCELLED],
    Status.COMPLETED: [],
    Status.CANCELLED: [],
}

# Lead statuses where the supplier still has to answer.
OPEN_LEAD_STATUSES = (Lead.Status.SENT, Lead.Status.VIEWED)


def error(message, field="non_field_errors"):
    return serializers.ValidationError({field: [message]})


# ---------------------------------------------------------------------------
# Status changes
# ---------------------------------------------------------------------------

def change_status(event_request, new_status, *, user, note=""):
    """Move the request to a new status if the move is allowed, and write the timeline."""
    old_status = event_request.status
    if new_status not in ALLOWED_MOVES[old_status]:
        raise error(f"Cannot move a request from {old_status} to {new_status}.", "status")

    now = timezone.now()
    event_request.status = new_status
    fields = ["status", "updated_at"]
    time_field = {
        Status.SUBMITTED: "submitted_at",
        Status.CONFIRMED: "confirmed_at",
        Status.COMPLETED: "completed_at",
        Status.CANCELLED: "cancelled_at",
    }.get(new_status)
    if time_field:
        setattr(event_request, time_field, now)
        fields.append(time_field)
    if new_status == Status.CANCELLED:
        event_request.cancel_reason = note
        fields.append("cancel_reason")

    with transaction.atomic():
        event_request.save(update_fields=fields)
        RequestStatusHistory.objects.create(
            request=event_request, from_status=old_status, to_status=new_status, note=note, changed_by=user
        )
        if new_status == Status.CANCELLED:
            # Suppliers should not keep working on a cancelled request.
            Lead.objects.filter(request_item__request=event_request, status__in=OPEN_LEAD_STATUSES).update(
                status=Lead.Status.CANCELLED, updated_at=now
            )

    if user is None or user.pk != event_request.customer_id:
        label = Status(new_status).label
        notify(
            event_request.customer,
            kind="request.status",
            title=f"Event request #{event_request.pk}: {label}",
            body=STATUS_MESSAGES.get(new_status, "") + (f" Note: {note}" if note else ""),
            data={"request_id": event_request.pk, "status": new_status},
        )


# What the customer is told when our team moves their request.
STATUS_MESSAGES = {
    Status.UNDER_REVIEW: "Our team is reviewing your request.",
    Status.SUPPLIERS_CONTACTED: "We have contacted suppliers for your event.",
    Status.CONFIRMED: "Your event is confirmed.",
    Status.COMPLETED: "Your event is completed. Thank you!",
    Status.CANCELLED: "Your request was cancelled.",
}


def add_history(event_request, *, user, note):
    """A timeline entry without a status change (e.g. rescheduled)."""
    RequestStatusHistory.objects.create(
        request=event_request,
        from_status=event_request.status,
        to_status=event_request.status,
        note=note,
        changed_by=user,
    )


def require_draft(event_request):
    if event_request.status != Status.DRAFT:
        raise error("Only a DRAFT request can be changed. Cancel it and create a new one if needed.")


def submit_request(event_request, user):
    require_draft(event_request)
    if event_request.event_date <= timezone.localdate():
        raise error("Event date must be in the future.", "event_date")
    if not event_request.items.exists():
        raise error("Add at least one service before submitting.")
    change_status(event_request, Status.SUBMITTED, user=user)
    notify_admins(
        kind="request.submitted",
        title=f"New event request #{event_request.pk}",
        body=f"{event_request.event_type.name} in {event_request.city.name} on {event_request.event_date:%d %b %Y}.",
        data={"request_id": event_request.pk},
    )


def estimated_total(event_request):
    """Sum of preferred listing price x quantity. Items without a listing are not counted."""
    total = Decimal("0")
    for item in event_request.items.all():
        if item.preferred_listing_id and item.preferred_listing:
            total += item.preferred_listing.price * item.quantity
    return total


def check_preferred_listing(listing_id, category_id):
    """The listing must be visible to customers and in the same category."""
    if listing_id is None:
        return None
    listing = visible_listings().filter(pk=listing_id).first()
    if listing is None:
        raise error("This listing is not available.", "preferred_listing_id")
    if listing.category_id != category_id:
        raise error("This listing is in another category.", "preferred_listing_id")
    return listing


# ---------------------------------------------------------------------------
# Matching and leads (admin)
# ---------------------------------------------------------------------------

def suggest_listings(item):
    """
    Listings that fit an item: same category, serving the request's city,
    visible to customers (so supplier approved + running plan).
    Cheapest first. Suppliers that already got this item are marked.
    """
    event_request = item.request
    return (
        visible_listings()
        .filter(category_id=item.category_id, cities__id=event_request.city_id)
        .select_related("supplier", "category")
        .prefetch_related("media")
        .distinct()
        .order_by("price", "id")
    )


def send_leads(item, *, listing_ids, admin_user, message=""):
    """Create one lead per listing's supplier. Returns (created_leads, skipped_listing_ids)."""
    event_request = item.request
    if event_request.status not in (Status.SUBMITTED, Status.UNDER_REVIEW, Status.SUPPLIERS_CONTACTED):
        raise error(f"Cannot send leads for a {event_request.status} request.")

    listings = {
        listing.pk: listing
        for listing in suggest_listings(item).filter(pk__in=listing_ids)
    }
    missing = [listing_id for listing_id in listing_ids if listing_id not in listings]
    if missing:
        raise error(f"These listings do not match this item or are not available: {missing}", "listing_ids")

    expires_at = timezone.now() + timedelta(hours=settings.LEAD_EXPIRY_HOURS)
    created, skipped = [], []
    with transaction.atomic():
        for listing_id in listing_ids:
            listing = listings[listing_id]
            try:
                with transaction.atomic():
                    lead = Lead.objects.create(
                        request_item=item,
                        supplier=listing.supplier,
                        listing=listing,
                        admin_message=message,
                        expires_at=expires_at,
                        sent_by=admin_user,
                    )
                created.append(lead)
            except IntegrityError:
                skipped.append(listing_id)  # this supplier already has a lead for this item

        if created and event_request.first_response_at is None:
            event_request.first_response_at = timezone.now()
            event_request.save(update_fields=["first_response_at", "updated_at"])
        if created and event_request.status != Status.SUPPLIERS_CONTACTED:
            change_status(event_request, Status.SUPPLIERS_CONTACTED, user=admin_user, note="Leads sent to suppliers.")

    for lead in created:
        notify(
            lead.supplier.user,
            kind="lead.new",
            title=f"New lead: {item.category.name}",
            body=f"{event_request.event_type.name} in {event_request.city.name} on "
                 f"{event_request.event_date:%d %b %Y}. Please answer within {settings.LEAD_EXPIRY_HOURS} hours.",
            data={"lead_id": lead.pk},
        )
    return created, skipped


# ---------------------------------------------------------------------------
# Supplier answers
# ---------------------------------------------------------------------------

def expire_if_old(lead):
    if lead.status in OPEN_LEAD_STATUSES and lead.expires_at <= timezone.now():
        lead.status = Lead.Status.EXPIRED
        lead.save(update_fields=["status", "updated_at"])


def mark_viewed(lead):
    expire_if_old(lead)
    if lead.status == Lead.Status.SENT:
        lead.status = Lead.Status.VIEWED
        lead.viewed_at = timezone.now()
        lead.save(update_fields=["status", "viewed_at", "updated_at"])


def check_can_answer(lead):
    expire_if_old(lead)
    if lead.status not in OPEN_LEAD_STATUSES:
        raise error(f"This lead is {lead.status} and cannot be answered.")


def answer_lead(lead, *, new_status, message="", quoted_price=None, decline_reason=""):
    check_can_answer(lead)
    if new_status in (Lead.Status.ACCEPTED, Lead.Status.QUOTED) and get_current_subscription(lead.supplier) is None:
        raise error("Your subscription has ended. Renew it to answer leads.")

    lead.status = new_status
    lead.supplier_message = message
    lead.quoted_price = quoted_price
    lead.decline_reason = decline_reason
    lead.responded_at = timezone.now()
    lead.save(update_fields=[
        "status", "supplier_message", "quoted_price", "decline_reason", "responded_at", "updated_at",
    ])

    event_request = lead.request_item.request
    title = f"{lead.supplier.business_name} {new_status.lower()} a lead (request #{event_request.pk})"
    body = f"Quoted Rs {quoted_price}." if quoted_price is not None else (decline_reason or message)
    data = {"request_id": event_request.pk, "lead_id": lead.pk}
    if event_request.assigned_to_id:
        notify(event_request.assigned_to, kind="lead.answered", title=title, body=body, data=data, email=False)
    else:
        notify_admins(kind="lead.answered", title=title, body=body, data=data)


def expire_old_leads():
    """Mark unanswered leads past their time as EXPIRED. Returns how many."""
    return Lead.objects.filter(status__in=OPEN_LEAD_STATUSES, expires_at__lte=timezone.now()).update(
        status=Lead.Status.EXPIRED, updated_at=timezone.now()
    )


# ---------------------------------------------------------------------------
# Connect, confirm, job done
# ---------------------------------------------------------------------------

def connect(lead, *, admin_user, platform_fee=None, agreed_price=None):
    event_request = lead.request_item.request
    if lead.status not in (Lead.Status.ACCEPTED, Lead.Status.QUOTED):
        raise error("Only an ACCEPTED or QUOTED lead can be connected.")
    if event_request.status not in (Status.SUPPLIERS_CONTACTED, Status.CONFIRMED):
        raise error(f"Cannot connect suppliers on a {event_request.status} request.")
    if Connection.objects.filter(lead=lead).exists():
        raise error("This lead is already connected.")

    try:
        with transaction.atomic():
            connection = Connection.objects.create(
                request=event_request,
                request_item=lead.request_item,
                supplier=lead.supplier,
                lead=lead,
                agreed_price=agreed_price if agreed_price is not None else lead.quoted_price,
                platform_fee=platform_fee,
                connected_by=admin_user,
            )
            add_history(
                event_request, user=admin_user,
                note=f"Connected with {lead.supplier.business_name} for {lead.request_item.category.name}.",
            )
    except IntegrityError:
        raise error("This supplier is already connected for this item.")

    category = lead.request_item.category.name
    notify(
        event_request.customer,
        kind="request.connected",
        title=f"Supplier for {category}: {lead.supplier.business_name}",
        body="You can now see their phone and email in your event request.",
        data={"request_id": event_request.pk, "connection_id": connection.pk},
    )
    notify(
        lead.supplier.user,
        kind="lead.connected",
        title=f"You are connected with the customer ({category})",
        body="The customer's phone and email are now in the lead.",
        data={"lead_id": lead.pk, "connection_id": connection.pk},
    )
    return connection


def customer_confirm(event_request, user):
    if event_request.status != Status.SUPPLIERS_CONTACTED:
        raise error("You can confirm only after suppliers were contacted.")
    if not event_request.connections.exists():
        raise error("Wait until our team connects you with a supplier.")
    change_status(event_request, Status.CONFIRMED, user=user, note="Confirmed by customer.")


def mark_job_done(connection):
    if connection.request.status not in (Status.CONFIRMED, Status.COMPLETED):
        raise error("The request must be CONFIRMED before marking the job done.")
    if connection.job_done_at:
        raise error("Already marked as done.")
    connection.job_done_at = timezone.now()
    connection.save(update_fields=["job_done_at"])
