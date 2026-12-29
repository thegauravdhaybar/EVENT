"""
Review rules. Views stay small and call these functions.
listings/ uses with_supplier_rating() to show stars on public listings.
"""
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Avg, Count, IntegerField, OuterRef, Subquery, Value
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework import serializers

from event_requests.models import Connection, EventRequest
from event_requests.services import close_past_requests
from notifications.services import notify

from .models import Review


def error(message, field="non_field_errors"):
    return serializers.ValidationError({field: [message]})


def visible_reviews():
    return Review.objects.filter(is_hidden=False)


def review_deadline_start():
    """Requests completed before this moment can no longer be reviewed."""
    return timezone.now() - timedelta(days=settings.REVIEW_WINDOW_DAYS)


def connections_to_review(customer):
    """Connected suppliers of my COMPLETED requests or supplier-marked-done connections not yet reviewed."""
    from django.db.models import Q

    close_past_requests(customer=customer)  # requests past their date complete now (no worker needed)
    return (
        Connection.objects.filter(
            Q(request__status=EventRequest.Status.COMPLETED, request__completed_at__gte=review_deadline_start())
            | Q(job_done_at__isnull=False),
            request__customer=customer,
            review__isnull=True,
        )
        .select_related("supplier", "request_item__category", "request__event_type", "lead__listing")
        .order_by("-job_done_at", "-request__completed_at", "id")
    )


def create_review(customer, *, connection_id, rating, comment, delivered):
    close_past_requests(customer=customer)
    connection = (
        Connection.objects.select_related("request", "supplier__user", "request_item__category", "lead__listing")
        .filter(pk=connection_id, request__customer=customer)
        .first()
    )
    if connection is None:
        raise error("Supplier connection not found.", "connection_id")
    event_request = connection.request
    if event_request.status != EventRequest.Status.COMPLETED and connection.job_done_at is None:
        raise error("You can review after your event is completed.")
    if event_request.completed_at and event_request.completed_at < review_deadline_start():
        raise error(f"Reviews can be written up to {settings.REVIEW_WINDOW_DAYS} days after the event.")

    try:
        with transaction.atomic():
            review = Review.objects.create(
                connection=connection,
                request=event_request,
                supplier=connection.supplier,
                customer=customer,
                listing=connection.lead.listing if connection.lead_id else None,
                rating=rating,
                comment=comment,
                delivered=delivered,
            )
    except IntegrityError:
        raise error("You already reviewed this supplier for this service.", "connection_id")

    service = connection.request_item.category.name
    if not delivered:
        # The delivery check: admin gets a ticket at once, marked HIGH.
        from support.models import Ticket
        from support.services import open_ticket

        open_ticket(
            customer,
            subject=f"Not delivered: {connection.supplier.business_name} ({service}), request #{event_request.pk}"[:150],
            category=Ticket.Category.DELIVERY,
            message=comment or "The customer says this service was not delivered.",
            request=event_request,
            review=review,
            priority=Ticket.Priority.HIGH,
            role="CUSTOMER",  # a review is always written from the customer side
        )

    notify(
        connection.supplier.user,
        kind="review.new",
        title=f"New {rating}-star review ({service})",
        body=(comment or "")[:200],
        data={"review_id": review.pk},
    )
    return review


def reply(review, text):
    review.supplier_reply = text
    review.replied_at = timezone.now()
    review.save(update_fields=["supplier_reply", "replied_at", "updated_at"])
    return review


def set_hidden(review, *, hidden, reason, admin_user):
    review.is_hidden = hidden
    review.hidden_reason = reason if hidden else ""
    review.hidden_by = admin_user if hidden else None
    review.save(update_fields=["is_hidden", "hidden_reason", "hidden_by", "updated_at"])
    return review


def rating_summary(reviews):
    """{"average": 4.3, "count": 12, "stars": {"5": 8, "4": 2, ...}} for a queryset of reviews."""
    data = reviews.aggregate(average=Avg("rating"), count=Count("id"))
    stars = {str(star): 0 for star in range(5, 0, -1)}
    for row in reviews.values("rating").annotate(total=Count("id")):
        stars[str(row["rating"])] = row["total"]
    return {
        "average": round(float(data["average"]), 1) if data["average"] is not None else None,
        "count": data["count"],
        "stars": stars,
    }


def with_supplier_rating(queryset, supplier_field="supplier"):
    """
    Add rating_average and rating_count (visible reviews of the supplier) to a
    queryset, e.g. listings. Subqueries, so joins in the main query cannot double count.
    """
    base = visible_reviews().filter(supplier=OuterRef(supplier_field)).order_by().values("supplier")
    return queryset.annotate(
        rating_average=Subquery(base.annotate(value=Avg("rating")).values("value")[:1]),
        rating_count=Coalesce(
            Subquery(base.annotate(value=Count("id")).values("value")[:1], output_field=IntegerField()),
            Value(0),
        ),
    )
