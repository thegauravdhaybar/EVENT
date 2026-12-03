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
            "tickets_to_answer": _tickets_to_answer(),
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
        **_dashboard_extras(),
        "revenue": {
            "today": money(paid.filter(paid_at__gte=day_start(today)).aggregate(total=Sum("amount"))["total"]),
            "this_month": money(paid.filter(paid_at__gte=month_start).aggregate(total=Sum("amount"))["total"]),
            "total_online": money(paid.aggregate(total=Sum("amount"))["total"]),
            "total_manual": money(manual.aggregate(total=Sum("price_paid"))["total"]),
        },
        "trends": trends(),
    }


def _tickets_to_answer():
    from support.models import Ticket

    return Ticket.objects.filter(status=Ticket.Status.OPEN).count()


def _dashboard_extras():
    """Reviews and help tickets on the dashboard (batch 6)."""
    from reviews.models import Review
    from reviews.services import rating_summary
    from support.models import Ticket
    from support.services import OPEN_STATUSES

    month_begin = day_start(timezone.localdate().replace(day=1))
    open_tickets = Ticket.objects.filter(status__in=OPEN_STATUSES)
    rating = rating_summary(Review.objects.filter(is_hidden=False))
    return {
        "support": {
            "open": open_tickets.count(),
            "unassigned": open_tickets.filter(assigned_to__isnull=True).count(),
            "high_priority": open_tickets.filter(priority=Ticket.Priority.HIGH).count(),
            "not_delivered_open": open_tickets.filter(category=Ticket.Category.DELIVERY).count(),
        },
        "reviews": {
            "average_rating": rating["average"],
            "count": rating["count"],
            "this_month": Review.objects.filter(created_at__gte=month_begin).count(),
            "not_delivered_this_month": Review.objects.filter(created_at__gte=month_begin, delivered=False).count(),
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
        .select_related("city")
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
            "city": supplier.city.name if supplier.city else "",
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


# ---------------------------------------------------------------------------
# Graph helpers (month by month)
#
# Grouping is done in Python on plain datetime ranges, not with TruncMonth,
# because MySQL month functions with time zones need MySQL's time zone tables.
# ---------------------------------------------------------------------------

def last_months(count=12):
    """["2026-01", ..., "2026-12"] ending with this month (India time)."""
    today = timezone.localdate()
    year, month = today.year, today.month
    keys = []
    for _ in range(count):
        keys.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return list(reversed(keys))


def month_start(key):
    year, month = (int(part) for part in key.split("-"))
    return day_start(datetime(year, month, 1).date())


def month_key(value):
    return timezone.localtime(value).strftime("%Y-%m")


def count_per_month(queryset, field, keys):
    counts = dict.fromkeys(keys, 0)
    since = month_start(keys[0])
    for value in queryset.filter(**{f"{field}__gte": since}).values_list(field, flat=True):
        key = month_key(value)
        if key in counts:
            counts[key] += 1
    return counts


def sum_per_month(queryset, field, amount_field, keys):
    sums = dict.fromkeys(keys, Decimal("0"))
    since = month_start(keys[0])
    for value, amount in queryset.filter(**{f"{field}__gte": since}).values_list(field, amount_field):
        key = month_key(value)
        if key in sums:
            sums[key] += amount or Decimal("0")
    return sums


def trends(months=12):
    """Series for the admin dashboard graphs: one row per month, oldest first."""
    keys = last_months(months)
    users = User.objects.exclude(role=User.Role.ADMIN)
    customers = count_per_month(users.filter(role=User.Role.CUSTOMER), "date_joined", keys)
    suppliers = count_per_month(users.filter(role=User.Role.SUPPLIER), "date_joined", keys)
    requests = count_per_month(EventRequest.objects.exclude(status=EventRequest.Status.DRAFT), "submitted_at", keys)
    connections = count_per_month(Connection.objects.all(), "connected_at", keys)
    online = sum_per_month(PaymentOrder.objects.filter(status=PaymentOrder.Status.PAID), "paid_at", "amount", keys)
    manual = sum_per_month(
        SupplierSubscription.objects.filter(source=SupplierSubscription.Source.MANUAL)
        .exclude(status=SupplierSubscription.Status.PENDING),
        "created_at", "price_paid", keys,
    )
    return [
        {
            "month": key,
            "new_customers": customers[key],
            "new_suppliers": suppliers[key],
            "requests": requests[key],
            "connections": connections[key],
            "revenue": money(online[key] + manual[key]),
        }
        for key in keys
    ]


def previous_range(date_from, date_to):
    """The period of the same length just before [date_from, date_to], or (None, None)."""
    if not (date_from and date_to):
        return None, None
    days = (date_to - date_from).days + 1
    return date_from - timedelta(days=days), date_from - timedelta(days=1)


def change_percent(current, previous):
    if previous in (None, 0):
        return None
    return round((current - previous) * 100 / previous, 1)


# ---------------------------------------------------------------------------
# Reviews report
# ---------------------------------------------------------------------------

def _review_summary(reviews):
    from reviews.services import rating_summary

    rating = rating_summary(reviews.filter(is_hidden=False))
    total = reviews.count()
    not_delivered = reviews.filter(delivered=False).count()
    return {
        "count": total,
        "average_rating": rating["average"],
        "delivered": total - not_delivered,
        "not_delivered": not_delivered,
        "not_delivered_percent": round(not_delivered * 100 / total, 1) if total else 0,
        "hidden": reviews.filter(is_hidden=True).count(),
        "replied_percent": round(reviews.exclude(supplier_reply="").count() * 100 / total, 1) if total else 0,
        "stars": rating["stars"],
    }


def reviews_report(*, date_from=None, date_to=None):
    """Ratings and the delivery check: averages, stars, worst / best suppliers, not delivered list."""
    from django.db.models import Avg

    from reviews.models import Review

    reviews = in_date_range(Review.objects.all(), "created_at", date_from, date_to)
    summary = _review_summary(reviews)
    previous_from, previous_to = previous_range(date_from, date_to)
    if previous_from:
        previous = _review_summary(in_date_range(Review.objects.all(), "created_at", previous_from, previous_to))
        summary["previous_period"] = {
            "date_from": previous_from, "date_to": previous_to,
            "count": previous["count"], "average_rating": previous["average_rating"],
            "count_change_percent": change_percent(summary["count"], previous["count"]),
        }

    keys = last_months(12)
    per_month = {key: [] for key in keys}
    for created_at, rating in reviews.filter(created_at__gte=month_start(keys[0]), is_hidden=False).values_list(
        "created_at", "rating"
    ):
        key = month_key(created_at)
        if key in per_month:
            per_month[key].append(rating)

    suppliers = list(
        reviews.filter(is_hidden=False)
        .values("supplier_id", "supplier__business_name", "supplier__city__name")
        .annotate(average=Avg("rating"), count=Count("id"))
    )
    for row in suppliers:
        row["average"] = round(float(row["average"]), 1)
    rows = [
        {"supplier_id": row["supplier_id"], "business_name": row["supplier__business_name"],
         "city": row["supplier__city__name"] or "", "average_rating": row["average"], "reviews": row["count"]}
        for row in suppliers
    ]

    not_delivered = (
        reviews.filter(delivered=False).select_related("supplier").prefetch_related("tickets").order_by("-created_at")[:20]
    )
    return {
        "summary": summary,
        "by_month": [
            {"month": key, "count": len(values),
             "average_rating": round(sum(values) / len(values), 1) if values else None}
            for key, values in per_month.items()
        ],
        "lowest_rated": sorted(rows, key=lambda row: (row["average_rating"], -row["reviews"]))[:10],
        "highest_rated": sorted(rows, key=lambda row: (-row["average_rating"], -row["reviews"]))[:10],
        "not_delivered": [
            {
                "review_id": review.pk,
                "supplier_id": review.supplier_id,
                "business_name": review.supplier.business_name,
                "request_id": review.request_id,
                "rating": review.rating,
                "comment": review.comment,
                "created_at": review.created_at,
                "tickets": [{"id": ticket.pk, "status": ticket.status} for ticket in review.tickets.all()],
            }
            for review in not_delivered
        ],
    }


# ---------------------------------------------------------------------------
# Support report
# ---------------------------------------------------------------------------

def _hours_between(pairs):
    hours = [(end - start).total_seconds() / 3600 for start, end in pairs if start and end]
    return round(sum(hours) / len(hours), 1) if hours else None


def _support_summary(tickets):
    from support.models import Ticket
    from support.services import OPEN_STATUSES

    total = tickets.count()
    return {
        "total": total,
        "open": tickets.filter(status__in=OPEN_STATUSES).count(),
        "high_priority_open": tickets.filter(status__in=OPEN_STATUSES, priority=Ticket.Priority.HIGH).count(),
        "unassigned_open": tickets.filter(status__in=OPEN_STATUSES, assigned_to__isnull=True).count(),
        "resolved_or_closed": tickets.filter(status__in=(Ticket.Status.RESOLVED, Ticket.Status.CLOSED)).count(),
        "avg_first_reply_hours": _hours_between(
            tickets.filter(first_staff_reply_at__isnull=False).values_list("created_at", "first_staff_reply_at")
        ),
        "avg_resolution_hours": _hours_between(
            tickets.filter(resolved_at__isnull=False).values_list("created_at", "resolved_at")
        ),
    }


def support_report(*, date_from=None, date_to=None):
    """Help tickets opened in the range: how many, what about, who, how fast we answer."""
    from support.models import Ticket
    from support.services import OPEN_STATUSES

    tickets = in_date_range(Ticket.objects.all(), "created_at", date_from, date_to)
    summary = _support_summary(tickets)
    previous_from, previous_to = previous_range(date_from, date_to)
    if previous_from:
        previous = _support_summary(in_date_range(Ticket.objects.all(), "created_at", previous_from, previous_to))
        summary["previous_period"] = {
            "date_from": previous_from, "date_to": previous_to, "total": previous["total"],
            "total_change_percent": change_percent(summary["total"], previous["total"]),
        }

    keys = last_months(12)
    opened = count_per_month(tickets, "created_at", keys)
    resolved = count_per_month(tickets.filter(resolved_at__isnull=False), "resolved_at", keys)
    return {
        "summary": summary,
        "by_status": counts_by(tickets, "status", Ticket.Status.values),
        "by_category": counts_by(tickets, "category", Ticket.Category.values),
        "by_role": counts_by(tickets, "role", ("CUSTOMER", "SUPPLIER")),
        "by_month": [{"month": key, "opened": opened[key], "resolved": resolved[key]} for key in keys],
        "open_by_admin": [
            {"admin_id": row["assigned_to_id"], "email": row["assigned_to__email"], "open": row["total"]}
            for row in Ticket.objects.filter(status__in=OPEN_STATUSES, assigned_to__isnull=False)
            .values("assigned_to_id", "assigned_to__email").annotate(total=Count("id")).order_by("-total")
        ],
    }


# ---------------------------------------------------------------------------
# Reports list (what the Reports page shows)
# ---------------------------------------------------------------------------

DATE_FILTERS = [
    {"name": "date_from", "type": "date", "required": False},
    {"name": "date_to", "type": "date", "required": False},
]

REPORTS = [
    {
        "key": "revenue", "title": "Revenue",
        "description": "Plan sales, online (Razorpay) and manual, by day or month and by plan.",
        "url": "/api/v1/admin/reports/revenue/", "method": "POST",
        "filters": DATE_FILTERS + [{"name": "group_by", "type": "choice", "choices": ["day", "month"], "required": False}],
        "export_url": "/api/v1/admin/exports/payments/",
    },
    {
        "key": "requests", "title": "Event requests",
        "description": "Requests by status, city, event type and service, connection rate, response time, leads.",
        "url": "/api/v1/admin/reports/requests/", "method": "POST", "filters": DATE_FILTERS,
        "export_url": "/api/v1/admin/exports/requests/",
    },
    {
        "key": "suppliers", "title": "Supplier performance",
        "description": "Per supplier: leads received, answered and won, connections and jobs done.",
        "url": "/api/v1/admin/reports/suppliers/", "method": "POST",
        "filters": DATE_FILTERS + [{"name": "limit", "type": "number", "required": False}],
        "export_url": "/api/v1/admin/exports/suppliers/",
    },
    {
        "key": "reviews", "title": "Reviews and delivery",
        "description": "Average rating, stars, best and worst rated suppliers, services reported as not delivered.",
        "url": "/api/v1/admin/reports/reviews/", "method": "POST", "filters": DATE_FILTERS, "export_url": None,
    },
    {
        "key": "support", "title": "Help tickets",
        "description": "Tickets by status, type and role, first reply and resolution time, open tickets per admin.",
        "url": "/api/v1/admin/reports/support/", "method": "POST", "filters": DATE_FILTERS, "export_url": None,
    },
]
