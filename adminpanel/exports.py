"""
CSV exports for the admin panel. Each function returns (file name, header, rows).
Rows are generated one by one, so big tables do not fill the memory.
"""
import csv

from django.http import StreamingHttpResponse
from django.utils import timezone

from accounts.models import SupplierProfile, User
from event_requests.models import EventRequest
from payments.models import PaymentOrder

from .models import AuditLog
from .reports import in_date_range


def csv_response(file_name, header, rows):
    """Stream a CSV file. Opens correctly in Excel (UTF-8 BOM)."""

    class Echo:
        def write(self, value):
            return value

    writer = csv.writer(Echo())

    def lines():
        yield "﻿"
        yield writer.writerow(header)
        for row in rows:
            yield writer.writerow([safe_cell(value) for value in row])

    response = StreamingHttpResponse(lines(), content_type="text/csv; charset=utf-8")
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    response["Content-Disposition"] = f'attachment; filename="{file_name}-{stamp}.csv"'
    return response


def safe_cell(value):
    """
    Stop "CSV injection": a cell starting with = + - @ could run as a formula in
    Excel. Such text gets a leading apostrophe. Numbers are left alone.
    """
    if value is None:
        return ""
    if hasattr(value, "tzinfo") and value.tzinfo is not None:
        return timezone.localtime(value).strftime("%Y-%m-%d %H:%M")
    text = str(value)
    if text and text[0] in "=+-@\t\r" and not isinstance(value, (int, float)) and not _is_number(text):
        return "'" + text
    return text


def _is_number(text):
    try:
        float(text)
        return True
    except ValueError:
        return False


# ---------------------------------------------------------------------------

def users_rows(filters):
    users = in_date_range(User.objects.select_related("customer_profile"), "date_joined",
                          filters.get("date_from"), filters.get("date_to")).order_by("id")
    if filters.get("role"):
        users = users.filter(role=filters["role"])
    header = ["id", "email", "phone", "role", "name", "is_active", "is_verified", "date_joined", "last_login"]

    def rows():
        for user in users.iterator(chunk_size=500):
            profile = getattr(user, "customer_profile", None) if user.role != User.Role.ADMIN else None
            name = (profile.full_name if profile else "") or user.get_full_name()
            yield [user.id, user.email, user.phone, user.role, name, user.is_active, user.is_verified,
                   user.date_joined, user.last_login]
    return "users", header, rows()


def suppliers_rows(filters):
    suppliers = in_date_range(SupplierProfile.objects.select_related("user", "city__state"), "created_at",
                              filters.get("date_from"), filters.get("date_to")).order_by("id")
    if filters.get("status"):
        suppliers = suppliers.filter(approval_status=filters["status"])
    header = ["id", "business_name", "owner_name", "email", "phone", "city", "state", "pincode", "status", "status_reason",
              "reviewed_at", "created_at"]

    def rows():
        for supplier in suppliers.iterator(chunk_size=500):
            yield [supplier.id, supplier.business_name, supplier.owner_name, supplier.user.email,
                   supplier.user.phone, supplier.city.name if supplier.city else "",
                   supplier.city.state.name if supplier.city else "", supplier.pincode, supplier.approval_status, supplier.status_reason,
                   supplier.reviewed_at, supplier.created_at]
    return "suppliers", header, rows()


def payments_rows(filters):
    payments = in_date_range(PaymentOrder.objects.select_related("supplier__user"), "created_at",
                             filters.get("date_from"), filters.get("date_to")).order_by("id")
    if filters.get("status"):
        payments = payments.filter(status=filters["status"])
    header = ["id", "invoice_number", "supplier_id", "business_name", "email", "plan", "months", "amount",
              "currency", "status", "razorpay_order_id", "razorpay_payment_id", "confirmed_by", "paid_at", "created_at"]

    def rows():
        for order in payments.iterator(chunk_size=500):
            yield [order.id, order.invoice_number, order.supplier_id, order.supplier.business_name,
                   order.supplier.user.email, order.plan_name, order.duration_months, order.amount, order.currency,
                   order.status, order.razorpay_order_id, order.razorpay_payment_id, order.confirmed_by,
                   order.paid_at, order.created_at]
    return "payments", header, rows()


def requests_rows(filters):
    requests = in_date_range(
        EventRequest.objects.exclude(status=EventRequest.Status.DRAFT)
        .select_related("customer", "event_type", "venue_type", "city__state", "assigned_to")
        .prefetch_related("items__category", "connections"),
        "submitted_at", filters.get("date_from"), filters.get("date_to"),
    ).order_by("id")
    if filters.get("status"):
        requests = requests.filter(status=filters["status"])
    header = ["id", "customer_email", "event_type", "event_date", "city", "state", "venue_type", "venue_pincode", "guest_count", "budget", "services",
              "status", "assigned_to", "connections", "submitted_at", "first_response_at", "completed_at",
              "cancel_reason"]

    def rows():
        for event_request in requests.iterator(chunk_size=200):
            services = ", ".join(item.category.name for item in event_request.items.all())
            yield [event_request.id, event_request.customer.email, event_request.event_type.name,
                   event_request.event_date, event_request.city.name, event_request.city.state.name,
                   event_request.venue_type.name if event_request.venue_type else "",
                   event_request.venue_pincode, event_request.guest_count,
                   event_request.budget, services, event_request.status,
                   event_request.assigned_to.email if event_request.assigned_to else "",
                   len(event_request.connections.all()), event_request.submitted_at,
                   event_request.first_response_at, event_request.completed_at, event_request.cancel_reason]
    return "event-requests", header, rows()


def audit_logs_rows(filters):
    logs = in_date_range(AuditLog.objects.select_related("actor"), "created_at",
                         filters.get("date_from"), filters.get("date_to")).order_by("id")
    header = ["id", "created_at", "actor_email", "action", "target_type", "target_id", "reason", "ip_address"]

    def rows():
        for log in logs.iterator(chunk_size=500):
            yield [log.id, log.created_at, log.actor.email if log.actor else "", log.action, log.target_type,
                   log.target_id, log.reason, log.ip_address]
    return "audit-logs", header, rows()
