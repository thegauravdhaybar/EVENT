"""
Event request rules. Views stay small and call these functions.
"""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers

from listings.services import visible_listings
from notifications.services import notify, notify_admins
from subscriptions.services import get_current_subscription

from .models import (
    Connection,
    EventRequest,
    EventRequestItem,
    EventRequestItemSupplierPreference,
    Lead,
    RequestStatusHistory,
)

Status = EventRequest.Status

# Which status may follow which. Admin uses "change status"; some moves also
# happen automatically (submit, send leads, customer confirm, cancel).
ALLOWED_MOVES = {
    Status.DRAFT: [Status.SUBMITTED, Status.SUPPLIERS_CONTACTED, Status.CANCELLED],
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

    if new_status == Status.COMPLETED:
        send_review_request(event_request)
    elif user is None or user.pk != event_request.customer_id:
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


def submit_request(event_request, user, acknowledge_sequential=False):
    require_draft(event_request)
    if event_request.event_date <= timezone.localdate():
        raise error("Event date must be in the future.", "event_date")
    if not event_request.venue_pincode:
        raise error("Add the venue pincode before submitting.", "venue_pincode")
    items = list(event_request.items.prefetch_related("supplier_preferences").all())
    if not items:
        raise error("Add at least one service before submitting.")

    if not acknowledge_sequential and not event_request.sequential_acknowledged:
        raise error(
            "You must acknowledge the sequential supplier contact process before submitting.",
            "acknowledge_sequential",
        )

    for item in items:
        if not item.supplier_preferences.exists() and not item.preferred_listing_id:
            raise error(
                f"Select at least one preferred supplier for {item.category.name} before submitting.",
                "items",
            )

    has_prior_order = (
        EventRequest.objects.filter(customer=event_request.customer)
        .exclude(pk=event_request.pk)
        .exclude(status=Status.DRAFT)
        .exists()
    )
    required_fee = Decimal("100.00") if has_prior_order else Decimal("0.00")
    if event_request.submission_fee != required_fee:
        event_request.submission_fee = required_fee
        event_request.save(update_fields=["submission_fee", "updated_at"])
    if required_fee > 0 and not event_request.is_fee_paid:
        raise error(
            "Your first event order is free. A ₹100 fee is required for subsequent event orders.",
            "submission_fee",
        )

    now = timezone.now()
    with transaction.atomic():
        event_request.sequential_acknowledged = True
        if event_request.sequential_acknowledged_at is None:
            event_request.sequential_acknowledged_at = now
        event_request.save(update_fields=["sequential_acknowledged", "sequential_acknowledged_at", "updated_at"])

        change_status(
            event_request,
            Status.SUPPLIERS_CONTACTED,
            user=user,
            note="Submitted by customer; contacting first-preference suppliers.",
        )

        for item in items:
            if not item.supplier_preferences.exists() and item.preferred_listing_id:
                EventRequestItemSupplierPreference.objects.create(
                    request_item=item,
                    listing_id=item.preferred_listing_id,
                    priority=1,
                    status=EventRequestItemSupplierPreference.Status.PENDING,
                )
            send_next_preferred_supplier(item, actor=user)

    transaction.on_commit(
        lambda: notify_admins(
            kind="request.submitted",
            title=f"New event request #{event_request.pk}",
            body=f"{event_request.event_type.name} in {event_request.city.name} on {event_request.event_date:%d %b %Y}.",
            data={"request_id": event_request.pk},
        )
    )


def estimated_total(event_request):
    """Sum of preferred listing price x quantity. Items without a listing are not counted."""
    total = Decimal("0")
    for item in event_request.items.all():
        if item.preferred_listing_id and item.preferred_listing:
            total += item.preferred_listing.price * item.quantity
    return total


def check_preferred_listing(listing_id, category_id, customer=None, city_id=None):
    """
    The listing must be visible to customers, in the same category, and serve the city if given.
    A supplier ordering as a customer cannot pick their own listing.
    """
    if listing_id is None:
        return None
    qs = visible_listings().filter(pk=listing_id).select_related("supplier")
    if city_id is not None:
        qs = qs.filter(Q(cities__id=city_id) | Q(serves_all_cities=True))
    listing = qs.first()
    if listing is None:
        raise error("This listing is not available.", "preferred_listing_id")
    if customer is not None and listing.supplier.user_id == customer.pk:
        raise error("You cannot choose your own listing.", "preferred_listing_id")
    if listing.category_id != category_id:
        raise error("This listing is in another category.", "preferred_listing_id")
    return listing


def set_item_preferences(item, listing_ids, customer=None):
    """
    Validate and save ordered supplier preferences for an EventRequestItem.
    Can be called on DRAFT requests, or on EXHAUSTED items to add more suppliers.
    """
    if not listing_ids:
        raise error("Select at least one preferred supplier.", "preferred_listing_ids")
    if len(listing_ids) != len(set(listing_ids)):
        raise error("Duplicate listings are not allowed in preferences.", "preferred_listing_ids")

    event_request = item.request
    if item.selection_status == EventRequestItem.SelectionStatus.CONFIRMED:
        raise error("Cannot change suppliers after this service item is confirmed.")

    validated_listings = []
    for lid in listing_ids:
        listing = check_preferred_listing(
            lid, item.category_id, customer=customer, city_id=event_request.city_id
        )
        validated_listings.append(listing)

    with transaction.atomic():
        if event_request.status == Status.DRAFT:
            item.supplier_preferences.all().delete()
            start_priority = 1
        else:
            # Append new preferences after existing ones (e.g. when EXHAUSTED)
            existing_listing_ids = set(item.supplier_preferences.values_list("listing_id", flat=True))
            validated_listings = [l for l in validated_listings if l.pk not in existing_listing_ids]
            if not validated_listings:
                raise error("All selected listings are already in the preference list.", "preferred_listing_ids")
            max_prio = item.supplier_preferences.order_by("-priority").values_list("priority", flat=True).first() or 0
            start_priority = max_prio + 1

        prefs = [
            EventRequestItemSupplierPreference(
                request_item=item,
                listing=listing,
                priority=start_priority + idx,
                status=EventRequestItemSupplierPreference.Status.PENDING,
            )
            for idx, listing in enumerate(validated_listings)
        ]
        EventRequestItemSupplierPreference.objects.bulk_create(prefs)
        if validated_listings and item.preferred_listing_id is None:
            item.preferred_listing = validated_listings[0]
            item.save(update_fields=["preferred_listing", "updated_at"])

    if event_request.status == Status.SUPPLIERS_CONTACTED and item.selection_status == EventRequestItem.SelectionStatus.EXHAUSTED:
        send_next_preferred_supplier(item, actor=customer)


def send_next_preferred_supplier(item, *, actor=None):
    """
    Contact the next PENDING preferred supplier for `item`.
    Uses select_for_update() to guarantee at most one active lead at a time.
    """
    with transaction.atomic():
        item = EventRequestItem.objects.select_for_update().select_related("request", "category").get(pk=item.pk)
        event_request = item.request
        if item.selection_status in (
            EventRequestItem.SelectionStatus.CONFIRMED,
            EventRequestItem.SelectionStatus.CANCELLED,
        ) or event_request.status in (Status.CANCELLED, Status.COMPLETED):
            return None

        now = timezone.now()
        expires_at = now + timedelta(hours=settings.LEAD_EXPIRY_HOURS)

        while True:
            pref = (
                EventRequestItemSupplierPreference.objects.select_for_update()
                .select_related("listing__supplier__user")
                .filter(request_item=item, status=EventRequestItemSupplierPreference.Status.PENDING)
                .order_by("priority", "id")
                .first()
            )
            if pref is None:
                item.selection_status = EventRequestItem.SelectionStatus.EXHAUSTED
                item.save(update_fields=["selection_status", "updated_at"])
                add_history(
                    event_request,
                    user=actor,
                    note=f"All preferred suppliers exhausted for {item.category.name}.",
                )
                transaction.on_commit(
                    lambda: (
                        notify(
                            event_request.customer,
                            kind="item.exhausted",
                            title=f"No suppliers available for {item.category.name}",
                            body="All selected suppliers declined or did not respond. You can add more suppliers.",
                            data={"request_id": event_request.pk, "item_id": item.pk},
                        ),
                        notify_admins(
                            kind="item.exhausted",
                            title=f"Suppliers exhausted: {item.category.name} (Request #{event_request.pk})",
                            body="All preferred suppliers were exhausted.",
                            data={"request_id": event_request.pk, "item_id": item.pk},
                        ),
                    )
                )
                return None

            try:
                with transaction.atomic():
                    lead = Lead.objects.create(
                        request_item=item,
                        supplier=pref.listing.supplier,
                        listing=pref.listing,
                        expires_at=expires_at,
                        sent_by=actor,
                    )
            except IntegrityError:
                pref.status = EventRequestItemSupplierPreference.Status.SKIPPED
                pref.save(update_fields=["status", "updated_at"])
                continue

            pref.status = EventRequestItemSupplierPreference.Status.CONTACTED
            pref.save(update_fields=["status", "updated_at"])
            item.current_preference_priority = pref.priority
            item.selection_status = EventRequestItem.SelectionStatus.SEARCHING
            item.save(update_fields=["current_preference_priority", "selection_status", "updated_at"])

            if event_request.first_response_at is None:
                event_request.first_response_at = now
                event_request.save(update_fields=["first_response_at", "updated_at"])

            transaction.on_commit(
                lambda lead_id=lead.pk, supplier_user=lead.supplier.user, cat_name=item.category.name: notify(
                    supplier_user,
                    kind="lead.new",
                    title=f"New lead: {cat_name}",
                    body=(
                        f"{event_request.event_type.name} in {event_request.city.name} on "
                        f"{event_request.event_date:%d %b %Y}. Please answer within {settings.LEAD_EXPIRY_HOURS} hours."
                    ),
                    data={"lead_id": lead_id, "request_id": event_request.pk},
                )
            )
            return lead


# ---------------------------------------------------------------------------
# Matching and leads (admin)
# ---------------------------------------------------------------------------

def suggest_listings(item):
    """
    Listings that fit an item: same category, serving the request's city,
    visible to customers (so supplier approved + running plan).
    Cheapest first. Suppliers that already got this item are marked.
    The customer's own listings are left out: a supplier who orders as a
    customer never gets a lead for their own request.
    """
    event_request = item.request
    return (
        visible_listings()
        .filter(Q(cities__id=event_request.city_id) | Q(serves_all_cities=True), category_id=item.category_id)
        .exclude(supplier__user_id=event_request.customer_id)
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
    with transaction.atomic():
        lead = Lead.objects.select_for_update().select_related(
            "request_item__request", "request_item__category", "supplier__user", "listing"
        ).get(pk=lead.pk)
        item = EventRequestItem.objects.select_for_update().get(pk=lead.request_item_id)
        event_request = item.request

        if event_request.status in (Status.CANCELLED, Status.COMPLETED):
            raise error(f"Cannot answer lead for a {event_request.status} request.")

        check_can_answer(lead)
        if new_status in (Lead.Status.ACCEPTED, Lead.Status.QUOTED) and get_current_subscription(lead.supplier) is None:
            raise error("Your subscription has ended. Renew it to answer leads.")

        now = timezone.now()
        lead.status = new_status
        lead.supplier_message = message
        lead.quoted_price = quoted_price
        lead.decline_reason = decline_reason
        lead.responded_at = now

        pref = EventRequestItemSupplierPreference.objects.filter(
            request_item=item, listing=lead.listing
        ).first()

        if new_status == Lead.Status.DECLINED:
            lead.save(update_fields=[
                "status", "supplier_message", "quoted_price", "decline_reason", "responded_at", "updated_at",
            ])
            if pref:
                pref.status = EventRequestItemSupplierPreference.Status.REJECTED
                pref.save(update_fields=["status", "updated_at"])
            add_history(
                event_request,
                user=lead.supplier.user,
                note=f"{lead.supplier.business_name} declined {item.category.name}.",
            )
            transaction.on_commit(
                lambda: (
                    notify(
                        event_request.customer,
                        kind="lead.declined",
                        title=f"Supplier declined {item.category.name}",
                        body="Moving to your next preferred supplier.",
                        data={"request_id": event_request.pk, "item_id": item.pk, "lead_id": lead.pk},
                    ),
                    notify_admins(
                        kind="lead.answered",
                        title=f"{lead.supplier.business_name} declined a lead (request #{event_request.pk})",
                        body=decline_reason or message,
                        data={"request_id": event_request.pk, "lead_id": lead.pk},
                    ),
                )
            )
            send_next_preferred_supplier(item, actor=lead.supplier.user)
        else:
            # ACCEPTED or QUOTED: wait for customer decision
            lead.customer_decision_status = Lead.CustomerDecisionStatus.PENDING
            lead.customer_decision_deadline = now + timedelta(hours=settings.CUSTOMER_DECISION_EXPIRY_HOURS)
            lead.save(update_fields=[
                "status", "supplier_message", "quoted_price", "decline_reason", "responded_at",
                "customer_decision_status", "customer_decision_deadline", "updated_at",
            ])
            if pref:
                pref.status = EventRequestItemSupplierPreference.Status.ACCEPTED
                pref.save(update_fields=["status", "updated_at"])
            item.selection_status = EventRequestItem.SelectionStatus.WAITING_CUSTOMER
            item.save(update_fields=["selection_status", "updated_at"])

            action_word = "sent a quotation" if new_status == Lead.Status.QUOTED else "accepted"
            price_note = f" (Rs {quoted_price})" if quoted_price is not None else ""
            add_history(
                event_request,
                user=lead.supplier.user,
                note=f"{lead.supplier.business_name} {action_word} for {item.category.name}{price_note}.",
            )
            transaction.on_commit(
                lambda: (
                    notify(
                        event_request.customer,
                        kind="lead.awaiting_customer",
                        title=f"Supplier {action_word} for {item.category.name}",
                        body=f"Please review and accept or reject within {settings.CUSTOMER_DECISION_EXPIRY_HOURS} hours.",
                        data={"request_id": event_request.pk, "item_id": item.pk, "lead_id": lead.pk},
                    ),
                    notify_admins(
                        kind="lead.answered",
                        title=f"{lead.supplier.business_name} {new_status.lower()} a lead (request #{event_request.pk})",
                        body=f"Quoted Rs {quoted_price}." if quoted_price is not None else message,
                        data={"request_id": event_request.pk, "lead_id": lead.pk},
                    ),
                )
            )


def customer_decide_lead(lead, *, customer, decision, reason=""):
    """Customer accepts or rejects an ACCEPTED/QUOTED lead."""
    with transaction.atomic():
        lead = Lead.objects.select_for_update().select_related(
            "request_item__request", "request_item__category", "supplier__user", "listing"
        ).get(pk=lead.pk)
        item = EventRequestItem.objects.select_for_update().get(pk=lead.request_item_id)
        event_request = EventRequest.objects.select_for_update().get(pk=item.request_id)

        if event_request.customer_id != customer.pk:
            raise error("You do not have permission to decide on this lead.")
        if event_request.status in (Status.CANCELLED, Status.COMPLETED):
            raise error(f"Cannot decide on a {event_request.status} request.")
        if item.selection_status == EventRequestItem.SelectionStatus.CONFIRMED:
            raise error("This service item is already confirmed.")
        if lead.status not in (Lead.Status.ACCEPTED, Lead.Status.QUOTED):
            raise error("Only an ACCEPTED or QUOTED lead can be decided.")
        if lead.customer_decision_status != Lead.CustomerDecisionStatus.PENDING:
            raise error(f"Customer decision is already {lead.customer_decision_status}.")

        now = timezone.now()
        pref = EventRequestItemSupplierPreference.objects.filter(
            request_item=item, listing=lead.listing
        ).first()

        if decision == "ACCEPT":
            lead.customer_decision_status = Lead.CustomerDecisionStatus.ACCEPTED
            lead.customer_decided_at = now
            lead.save(update_fields=["customer_decision_status", "customer_decided_at", "updated_at"])

            agreed_price = (
                lead.quoted_price
                if lead.quoted_price is not None
                else (lead.listing.price if lead.listing else None)
            )
            connection = Connection.objects.create(
                request=event_request,
                request_item=item,
                supplier=lead.supplier,
                lead=lead,
                agreed_price=agreed_price,
                connected_by=customer,
            )
            item.selection_status = EventRequestItem.SelectionStatus.CONFIRMED
            item.confirmed_lead = lead
            item.save(update_fields=["selection_status", "confirmed_lead", "updated_at"])

            add_history(
                event_request,
                user=customer,
                note=f"Customer accepted {lead.supplier.business_name} for {item.category.name}.",
            )

            # Check if all items are now CONFIRMED
            all_confirmed = not event_request.items.exclude(
                selection_status=EventRequestItem.SelectionStatus.CONFIRMED
            ).exists()
            if all_confirmed and event_request.status != Status.CONFIRMED:
                change_status(
                    event_request,
                    Status.CONFIRMED,
                    user=customer,
                    note="All service items confirmed by customer.",
                )

            transaction.on_commit(
                lambda: (
                    notify(
                        lead.supplier.user,
                        kind="lead.connected",
                        title=f"Booking confirmed: {item.category.name}",
                        body="The customer accepted your response. Contact details are now shared.",
                        data={"lead_id": lead.pk, "connection_id": connection.pk},
                    ),
                    notify_admins(
                        kind="request.connected",
                        title=f"Customer confirmed {lead.supplier.business_name} (Request #{event_request.pk})",
                        body=f"Service: {item.category.name}.",
                        data={"request_id": event_request.pk, "connection_id": connection.pk},
                    ),
                )
            )
            return connection

        elif decision == "REJECT":
            lead.customer_decision_status = Lead.CustomerDecisionStatus.REJECTED
            lead.customer_decided_at = now
            lead.customer_rejection_reason = reason
            lead.save(update_fields=[
                "customer_decision_status", "customer_decided_at", "customer_rejection_reason", "updated_at",
            ])
            if pref:
                pref.status = EventRequestItemSupplierPreference.Status.REJECTED
                pref.save(update_fields=["status", "updated_at"])

            add_history(
                event_request,
                user=customer,
                note=f"Customer rejected {lead.supplier.business_name} for {item.category.name}.",
            )
            transaction.on_commit(
                lambda: (
                    notify(
                        lead.supplier.user,
                        kind="lead.customer_rejected",
                        title=f"Customer declined your response ({item.category.name})",
                        body=reason or "The customer chose to move to another supplier.",
                        data={"lead_id": lead.pk, "request_id": event_request.pk},
                    ),
                    notify_admins(
                        kind="lead.customer_rejected",
                        title=f"Customer rejected {lead.supplier.business_name} (Request #{event_request.pk})",
                        body=reason or "Moving to next preferred supplier.",
                        data={"request_id": event_request.pk, "lead_id": lead.pk},
                    ),
                )
            )
            send_next_preferred_supplier(item, actor=customer)
            return None
        else:
            raise error("Decision must be ACCEPT or REJECT.", "decision")


def expire_old_leads(supplier_user=None):
    """Mark unanswered leads past their time as EXPIRED and advance sequence. Idempotent."""
    now = timezone.now()
    qs = Lead.objects.filter(status__in=OPEN_LEAD_STATUSES, expires_at__lte=now)
    if supplier_user is not None:
        qs = qs.filter(supplier__user=supplier_user)
    lead_ids = list(qs.values_list("id", flat=True))
    expired_count = 0
    for lid in lead_ids:
        with transaction.atomic():
            lead = (
                Lead.objects.select_for_update()
                .select_related("request_item__request", "request_item__category", "listing")
                .filter(pk=lid, status__in=OPEN_LEAD_STATUSES, expires_at__lte=now)
                .first()
            )
            if lead is None:
                continue
            lead.status = Lead.Status.EXPIRED
            lead.save(update_fields=["status", "updated_at"])
            expired_count += 1

            pref = EventRequestItemSupplierPreference.objects.filter(
                request_item_id=lead.request_item_id, listing_id=lead.listing_id
            ).first()
            if pref and pref.status == EventRequestItemSupplierPreference.Status.CONTACTED:
                pref.status = EventRequestItemSupplierPreference.Status.EXPIRED
                pref.save(update_fields=["status", "updated_at"])

            add_history(
                lead.request_item.request,
                user=None,
                note=f"Supplier response expired for {lead.request_item.category.name}; moving to next supplier.",
            )
            send_next_preferred_supplier(lead.request_item, actor=None)
    return expired_count


def expire_customer_decisions():
    """Expire pending customer decisions past their deadline and advance sequence. Idempotent."""
    now = timezone.now()
    lead_ids = list(
        Lead.objects.filter(
            customer_decision_status=Lead.CustomerDecisionStatus.PENDING,
            customer_decision_deadline__lte=now,
        ).values_list("id", flat=True)
    )
    expired_count = 0
    for lid in lead_ids:
        with transaction.atomic():
            lead = (
                Lead.objects.select_for_update()
                .select_related("request_item__request", "request_item__category", "listing")
                .filter(
                    pk=lid,
                    customer_decision_status=Lead.CustomerDecisionStatus.PENDING,
                    customer_decision_deadline__lte=now,
                )
                .first()
            )
            if lead is None:
                continue
            lead.customer_decision_status = Lead.CustomerDecisionStatus.EXPIRED
            lead.save(update_fields=["customer_decision_status", "updated_at"])
            expired_count += 1

            pref = EventRequestItemSupplierPreference.objects.filter(
                request_item_id=lead.request_item_id, listing_id=lead.listing_id
            ).first()
            if pref and pref.status == EventRequestItemSupplierPreference.Status.ACCEPTED:
                pref.status = EventRequestItemSupplierPreference.Status.EXPIRED
                pref.save(update_fields=["status", "updated_at"])

            add_history(
                lead.request_item.request,
                user=None,
                note=f"Customer decision timed out for {lead.request_item.category.name}; moving to next supplier.",
            )
            send_next_preferred_supplier(lead.request_item, actor=None)
    return expired_count


# ---------------------------------------------------------------------------
# After the event date: close the request by itself
#
# Real life: people are busy at a wedding and nobody taps "done". So nobody
# has to. The day after the event date:
#   - a request with a connected supplier becomes COMPLETED, and the customer
#     is asked once to review (stars + "was it delivered?")
#   - a request where no supplier was ever connected becomes CANCELLED
#     ("Event date passed")
# This runs when the request is read (customer or admin screens), for the
# customer when they open the app, and from housekeeping. No worker needed.
# Supplier "mark done" is still there but optional: it changes nothing here.
# ---------------------------------------------------------------------------

PAST_EVENT_STATUSES = (
    Status.SUBMITTED, Status.UNDER_REVIEW, Status.SUPPLIERS_CONTACTED, Status.CONFIRMED,
)
AUTO_COMPLETE_NOTE = "Completed automatically after the event date."
AUTO_CANCEL_NOTE = "Event date passed."


def close_past_requests(customer=None, limit=200):
    """Close open requests whose event date is before today. Returns how many were closed."""
    past = EventRequest.objects.filter(status__in=PAST_EVENT_STATUSES, event_date__lt=timezone.localdate())
    if customer is not None:
        past = past.filter(customer=customer)
    closed = 0
    for event_request in past.select_related("customer").order_by("event_date", "id")[:limit]:
        if event_request.connections.exists():
            closed += _close(event_request, Status.COMPLETED, AUTO_COMPLETE_NOTE)
        else:
            closed += _close(event_request, Status.CANCELLED, AUTO_CANCEL_NOTE)
    return closed


def _close(event_request, new_status, note):
    """
    Move to COMPLETED / CANCELLED without a user. The conditional update means
    two processes doing this at the same moment change (and notify) only once.
    """
    old_status = event_request.status
    now = timezone.now()
    fields = {"status": new_status, "updated_at": now}
    if new_status == Status.COMPLETED:
        fields["completed_at"] = now
    else:
        fields.update(cancelled_at=now, cancel_reason=note)
    with transaction.atomic():
        changed = EventRequest.objects.filter(pk=event_request.pk, status=old_status).update(**fields)
        if not changed:
            return 0
        RequestStatusHistory.objects.create(
            request=event_request, from_status=old_status, to_status=new_status, note=note, changed_by=None
        )
        if new_status == Status.CANCELLED:
            Lead.objects.filter(request_item__request=event_request, status__in=OPEN_LEAD_STATUSES).update(
                status=Lead.Status.CANCELLED, updated_at=now
            )
    for field, value in fields.items():
        setattr(event_request, field, value)

    if new_status == Status.COMPLETED:
        send_review_request(event_request)
    else:
        notify(
            event_request.customer,
            kind="request.status",
            title=f"Event request #{event_request.pk}: {Status(new_status).label}",
            body="The event date has passed and no supplier was connected, so the request was closed.",
            data={"request_id": event_request.pk, "status": new_status},
        )
    return 1


def send_review_request(event_request):
    """Ask the customer once to rate the connected supplier(s). Safe to call many times."""
    claimed = EventRequest.objects.filter(pk=event_request.pk, review_requested_at__isnull=True).update(
        review_requested_at=timezone.now()
    )
    if not claimed:
        return False
    names = ", ".join(sorted({
        name for name in event_request.connections.values_list("supplier__business_name", flat=True)
    }))
    notify(
        event_request.customer,
        kind="review.request",
        title="How was your event?",
        body=f"Please rate {names or 'your supplier'} and tell us if everything was delivered. It takes 10 seconds.",
        data={"request_id": event_request.pk},
    )
    return True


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


# ---------------------------------------------------------------------------
# Supplier dashboard (cards + graph + per listing)
# ---------------------------------------------------------------------------

WON_LEAD_STATUSES = (Lead.Status.ACCEPTED, Lead.Status.QUOTED)
ANSWERED_LEAD_STATUSES = (Lead.Status.ACCEPTED, Lead.Status.QUOTED, Lead.Status.DECLINED)


def supplier_dashboard(supplier):
    """Everything the supplier app home screen needs, in one answer."""
    from django.db.models import Count, Q

    from adminpanel.reports import count_per_month, day_start, last_months
    from listings.models import Listing
    from listings.services import count_active_listings, visible_listings
    from reviews.services import rating_summary, visible_reviews
    from subscriptions.services import (
        days_left, expire_finished_subscriptions, send_renewal_reminders,
    )
    from support.models import Ticket
    from support.services import OPEN_STATUSES as OPEN_TICKET_STATUSES

    # Bring this supplier's data up to date first (no worker needed).
    expire_old_leads(supplier_user=supplier.user)
    expire_finished_subscriptions(supplier=supplier)
    send_renewal_reminders(supplier=supplier)
    close_past_requests_for_supplier(supplier)

    now = timezone.now()
    today = timezone.localdate()
    month_begin = day_start(today.replace(day=1))
    last_90_days = now - timedelta(days=90)

    leads = Lead.objects.filter(supplier=supplier)
    connections = Connection.objects.filter(supplier=supplier)
    recent = leads.filter(created_at__gte=last_90_days)
    received = recent.exclude(status=Lead.Status.CANCELLED).count()
    answered = recent.filter(status__in=ANSWERED_LEAD_STATUSES).count()
    response_hours = [
        (responded - created).total_seconds() / 3600
        for created, responded in recent.filter(responded_at__isnull=False).values_list("created_at", "responded_at")
    ]

    upcoming = (
        connections.filter(
            request__status__in=(Status.SUPPLIERS_CONTACTED, Status.CONFIRMED), request__event_date__gte=today
        )
        .select_related("request__event_type", "request__city", "request_item__category")
        .order_by("request__event_date", "id")
    )
    current = get_current_subscription(supplier)
    rating = rating_summary(visible_reviews().filter(supplier=supplier))

    keys = last_months(6)
    lead_months = count_per_month(leads, "created_at", keys)
    won_months = count_per_month(leads.filter(status__in=WON_LEAD_STATUSES), "created_at", keys)
    connection_months = count_per_month(connections, "connected_at", keys)

    live_ids = set(visible_listings().filter(supplier=supplier).values_list("id", flat=True))
    lead_stats = {
        row["listing_id"]: row
        for row in leads.filter(listing__isnull=False).values("listing_id").annotate(
            lead_count=Count("id"),
            won_count=Count("id", filter=Q(status__in=WON_LEAD_STATUSES)),
            connection_count=Count("connection"),
        )
    }
    by_listing = sorted(
        Listing.objects.filter(supplier=supplier).only("id", "title", "status"),
        key=lambda listing: (-lead_stats.get(listing.pk, {}).get("lead_count", 0), listing.title),
    )

    return {
        "profile": {"business_name": supplier.business_name, "approval_status": supplier.approval_status},
        "subscription": {
            "has_active_plan": current is not None,
            "plan_name": current.plan.name if current else None,
            "expires_at": current.expires_at if current else None,
            "days_left": days_left(current),
            "listings_used": count_active_listings(supplier),
            "listings_limit": current.max_active_listings if current else 0,
        },
        "cards": {
            "new_leads": leads.filter(status__in=OPEN_LEAD_STATUSES, expires_at__gt=now).count(),
            "leads_this_month": leads.filter(created_at__gte=month_begin).count(),
            "won_this_month": leads.filter(created_at__gte=month_begin, status__in=WON_LEAD_STATUSES).count(),
            "answer_rate_percent_90_days": round(answered * 100 / received, 1) if received else 0,
            "avg_response_hours_90_days": round(sum(response_hours) / len(response_hours), 1) if response_hours else None,
            "connections_this_month": connections.filter(connected_at__gte=month_begin).count(),
            "upcoming_jobs": upcoming.count(),
            "completed_jobs": connections.filter(request__status=Status.COMPLETED).count(),
            "rating_average": rating["average"],
            "rating_count": rating["count"],
            "live_listings": len(live_ids),
            "listings_waiting_approval": Listing.objects.filter(
                supplier=supplier, status=Listing.Status.PENDING_APPROVAL
            ).count(),
            "open_tickets": Ticket.objects.filter(user=supplier.user, status__in=OPEN_TICKET_STATUSES).count(),
        },
        "upcoming_events": [
            {
                "connection_id": connection.pk,
                "lead_id": connection.lead_id,
                "request_id": connection.request_id,
                "event_date": connection.request.event_date,
                "event_type": connection.request.event_type.name,
                "city": connection.request.city.name,
                "service": connection.request_item.category.name,
            }
            for connection in upcoming[:5]
        ],
        "trends": [
            {"month": key, "leads": lead_months[key], "won": won_months[key], "connections": connection_months[key]}
            for key in keys
        ],
        "by_listing": [
            {
                "listing_id": listing.pk,
                "title": listing.title,
                "status": listing.status,
                "is_live": listing.pk in live_ids,
                "leads": lead_stats.get(listing.pk, {}).get("lead_count", 0),
                "won": lead_stats.get(listing.pk, {}).get("won_count", 0),
                "connections": lead_stats.get(listing.pk, {}).get("connection_count", 0),
            }
            for listing in by_listing
        ],
    }


def close_past_requests_for_supplier(supplier):
    """Close past-date requests this supplier is connected to (so 'completed jobs' is right)."""
    customers = (
        EventRequest.objects.filter(
            connections__supplier=supplier, status__in=PAST_EVENT_STATUSES, event_date__lt=timezone.localdate()
        )
        .values_list("customer_id", flat=True)
        .distinct()
    )
    from accounts.models import User

    for customer in User.objects.filter(pk__in=list(customers)[:50]):
        close_past_requests(customer=customer)
