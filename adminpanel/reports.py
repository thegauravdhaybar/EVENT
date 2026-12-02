"""
Numbers for the admin dashboard, reports and CSV exports.

Dates: filters use "from the start of date_from to the end of date_to" in
India time, written as plain datetime ranges. (MySQL's __date lookups need
time zone tables that a fresh MySQL on Windows does not have.)
"""
from collections import OrderedDict
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone

from accounts.models import SupplierProfile, User
from event_requests.models import Connection, EventRequest, EventRequestItem, Lead
from listings.models import Listing
from listings.services import visible_listings
from payments.models import PaymentOrder
from subscriptions.models import SupplierSubscription
from subscriptions.services import active_subscriptions


def day_start(day):
    """Aware datetime for 00:00 India time of this date."""
    return timezone.make_aware(datetime.combine(day, time.min))


def in_date_range(queryset, field, date_from=None, date_to=None):
    if date_from:
        queryset = queryset.filter(**{f"{field}__gte": day_start(date_from)})
    if date_to:
        queryset = queryset.filter(**{f"{field}__lt": day_start(date_to + timedelta(days=1))})
    return queryset


def money(value):
    return str((value or Decimal("0")).quantize(Decimal("0.01")))


def counts_by(queryset, field, choices):
    counts = {choice: 0 for choice in choices}
    for row in queryset.values(field).annotate(total=Count("id")):
        counts[row[field]] = row["total"]
    return counts


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

def dashboard():
    now = timezone.now()
    today = timezone.localdate()
    month_start = day_start(today.replace(day=1))

    paid = PaymentOrder.objects.filter(status=PaymentOrder.Status.PAID)
    manual = SupplierSubscription.objects.filter(source=SupplierSubscription.Source.MANUAL).exclude(
        status=SupplierSubscription.Status.PENDING
    )
    request_counts = counts_by(
        EventRequest.objects.exclude(status=EventRequest.Status.DRAFT), "status", EventRequest.Status.values
    )
    request_counts.pop(EventRequest.Status.DRAFT, None)
    open_statuses = (
        EventRequest.Status.SUBMITTED, EventRequest.Status.UNDER_REVIEW,
        EventRequest.Status.SUPPLIERS_CONTACTED, EventRequest.Status.CONFIRMED,
    )

    return {
        "to_do": {
            "suppliers_to_review": SupplierProfile.objects.filter(
                approval_status=SupplierProfile.ApprovalStatus.PENDING
            ).count(),
            "listings_to_review": Listing.objects.filter(status=Listing.Status.PENDING_APPROVAL).count(),
            "new_requests": request_counts[EventRequest.Status.SUBMITTED],
            "unassigned_requests": EventRequest.objects.filter(
                status__in=open_statuses, assigned_to__isnull=True
            ).count(),
        },
        "users": {
            "customers": User.objects.filter(role=User.Role.CUSTOMER, is_active=True).count(),
            "suppliers": User.objects.filter(role=User.Role.SUPPLIER, is_active=True).count(),
            "new_this_month": User.objects.filter(date_joined__gte=month_start).exclude(role=User.Role.ADMIN).count(),
        },
        "suppliers": counts_by(SupplierProfile.objects.all(), "approval_status", SupplierProfile.ApprovalStatus.values),
        "listings": {
            "live": visible_listings().count(),
            "pending_approval": Listing.objects.filter(status=Listing.Status.PENDING_APPROVAL).count(),
        },
        "subscriptions": {
            "running": active_subscriptions(now).values("supplier").distinct().count(),
            "ending_in_7_days": active_subscriptions(now).filter(expires_at__lte=now + timedelta(days=7)).count(),
        },
        "requests": {**request_counts, "open": sum(request_counts[s] for s in open_statuses)},
        "leads": {
            "waiting_for_supplier": Lead.objects.filter(
                status__in=(Lead.Status.SENT, Lead.Status.VIEWED), expires_at__gt=now
            ).count(),
            "connections_this_month": Connection.objects.filter(connected_at__gte=month_start).count(),
        },
        "revenue": {
            "today": money(paid.filter(paid_at__gte=day_start(today)).aggregate(total=Sum("amount"))["total"]),
            "this_month": money(paid.filter(paid_at__gte=month_start).aggregate(total=Sum("amount"))["total"]),
            "total_online": money(paid.aggregate(total=Sum("amount"))["total"]),
            "total_manual": money(manual.aggregate(total=Sum("price_paid"))["total"]),
        },
    }


# ---------------------------------------------------------------------------
# Revenue report
# ---------------------------------------------------------------------------

def revenue_report(*, date_from=None, date_to=None, group_by="month"):
    """Online (Razorpay) + manual (offline) plan sales, grouped by day or month."""
    online = in_date_range(
        PaymentOrder.objects.filter(status=PaymentOrder.Status.PAID), "paid_at", date_from, date_to
    ).values_list("paid_at", "amount", "plan_name")
    manual = in_date_range(
        SupplierSubscription.objects.filter(source=SupplierSubscription.Source.MANUAL)
        .exclude(status=SupplierSubscription.Status.PENDING),
        "created_at", date_from, date_to,
    ).values_list("created_at", "price_paid", "plan__name")

    periods = OrderedDict()
    plans = {}
    totals = {"online": Decimal("0"), "manual": Decimal("0"), "count": 0}

    def add(when, amount, plan_name, kind):
        local = timezone.localtime(when).date()
        key = local.strftime("%Y-%m") if group_by == "month" else local.isoformat()
        row = periods.setdefault(key, {"period": key, "online": Decimal("0"), "manual": Decimal("0"), "count": 0})
        row[kind] += amount
        row["count"] += 1
        plan = plans.setdefault(plan_name, {"plan_name": plan_name, "amount": Decimal("0"), "count": 0})
        plan["amount"] += amount
        plan["count"] += 1
        totals[kind] += amount
        totals["count"] += 1

    for when, amount, plan_name in online:
        add(when, amount, plan_name, "online")
    for when, amount, plan_name in manual:
        add(when, amount, plan_name, "manual")

    rows = []
    for key in sorted(periods):
        row = periods[key]
        rows.append({
            "period": key,
            "online": money(row["online"]),
            "manual": money(row["manual"]),
            "total": money(row["online"] + row["manual"]),
            "count": row["count"],
        })
    return {
        "total": money(totals["online"] + totals["manual"]),
        "total_online": money(totals["online"]),
        "total_manual": money(totals["manual"]),
        "count": totals["count"],
        "rows": rows,
        "by_plan": sorted(
            ({**plan, "amount": money(plan["amount"])} for plan in plans.values()),
            key=lambda plan: plan["plan_name"],
        ),
    }


# ---------------------------------------------------------------------------
# Requests report
# ---------------------------------------------------------------------------

def requests_report(*, date_from=None, date_to=None):
    """Submitted requests in the range: where, what, how fast we answered, how many got connected."""
    requests = in_date_range(
        EventRequest.objects.exclude(status=EventRequest.Status.DRAFT), "submitted_at", date_from, date_to
    )
    total = requests.count()
    connected = requests.filter(connections__isnull=False).distinct().count()

    response_hours = [
        (first - submitted).total_seconds() / 3600
        for submitted, first in requests.filter(first_response_at__isnull=False).values_list(
            "submitted_at", "first_response_at"
        )
    ]
    leads = Lead.objects.filter(request_item__request__in=requests)
    lead_counts = counts_by(leads, "status", Lead.Status.values)
    answered = lead_counts[Lead.Status.ACCEPTED] + lead_counts[Lead.Status.QUOTED] + lead_counts[Lead.Status.DECLINED]
    sent = sum(lead_counts.values())

    return {
        "total": total,
        "by_status": counts_by(requests, "status", [s for s in EventRequest.Status.values if s != "DRAFT"]),
        "by_city": list(requests.values("city__name").annotate(total=Count("id")).order_by("-total", "city__name")),
        "by_event_type": list(
            requests.values("event_type__name").annotate(total=Count("id")).order_by("-total", "event_type__name")
        ),
        "by_category": list(
            EventRequestItem.objects.filter(request__in=requests)
            .values("category__name").annotate(total=Count("id")).order_by("-total", "category__name")
        ),
        "connected_requests": connected,
        "connection_rate_percent": round(connected * 100 / total, 1) if total else 0,
        "avg_first_response_hours": round(sum(response_hours) / len(response_hours), 1) if response_hours else None,
        "leads": {
            **lead_counts,
            "sent": sent,
            "answer_rate_percent": round(answered * 100 / sent, 1) if sent else 0,
        },
    }


# ---------------------------------------------------------------------------
# Supplier performance
# ---------------------------------------------------------------------------

def supplier_report(*, date_from=None, date_to=None, limit=50):
    """Per supplier: leads received / answered / won, connections, jobs done. Busiest first."""
    lead_filter = Q()
    connection_filter = Q()
    if date_from:
        lead_filter &= Q(leads__created_at__gte=day_start(date_from))
        connection_filter &= Q(connections__connected_at__gte=day_start(date_from))
    if date_to:
        end = day_start(date_to + timedelta(days=1))
        lead_filter &= Q(leads__created_at__lt=end)
        connection_filter &= Q(connections__connected_at__lt=end)

    answered = Q(leads__status__in=(Lead.Status.ACCEPTED, Lead.Status.QUOTED, Lead.Status.DECLINED))
    won = Q(leads__status__in=(Lead.Status.ACCEPTED, Lead.Status.QUOTED))
    suppliers = (
        SupplierProfile.objects.filter(approval_status=SupplierProfile.ApprovalStatus.APPROVED)
        .annotate(
            leads_received=Count("leads", filter=lead_filter, distinct=True),
            leads_answered=Count("leads", filter=lead_filter & answered, distinct=True),
            leads_won=Count("leads", filter=lead_filter & won, distinct=True),
        )
        .order_by("-leads_received", "business_name")[:limit]
    )
    connection_counts = {
        row["id"]: row
        for row in SupplierProfile.objects.filter(pk__in=[s.pk for s in suppliers]).values("id").annotate(
            connection_count=Count("connections", filter=connection_filter, distinct=True),
            jobs_done_count=Count(
                "connections", filter=connection_filter & Q(connections__job_done_at__isnull=False), distinct=True
            ),
        )
    }
    rows = []
    for supplier in suppliers:
        extra = connection_counts.get(supplier.pk, {})
        rows.append({
            "supplier_id": supplier.pk,
            "business_name": supplier.business_name,
            "city": supplier.city,
            "leads_received": supplier.leads_received,
            "leads_answered": supplier.leads_answered,
            "leads_won": supplier.leads_won,
            "answer_rate_percent": round(supplier.leads_answered * 100 / supplier.leads_received, 1)
            if supplier.leads_received else 0,
            "connections": extra.get("connection_count", 0),
            "jobs_done": extra.get("jobs_done_count", 0),
        })
    rows.sort(key=lambda row: (-row["connections"], -row["leads_received"], row["business_name"]))
    return rows
