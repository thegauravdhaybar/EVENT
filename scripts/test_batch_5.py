"""
Batch 5 tests: admin dashboard, reports, CSV exports, Swagger/OpenAPI,
security checks over the whole API, and one full end-to-end flow that uses
every app through the APIs (register -> approve -> pay -> list -> browse ->
request -> lead -> quote -> connect -> confirm -> done -> reports).

Run from the project folder (where manage.py is):

    python scripts/test_batch_5.py

To run every batch one after another:   python scripts/test_all.py
"""
import csv
import hashlib
import hmac
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.core import mail  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.test import TestCase, override_settings  # noqa: E402
from django.urls import URLPattern, URLResolver, get_resolver  # noqa: E402
from django.utils import timezone  # noqa: E402
from rest_framework.permissions import AllowAny  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from accounts.models import CustomerProfile, SupplierProfile, User  # noqa: E402
from adminpanel.exports import safe_cell  # noqa: E402
from adminpanel.models import AuditLog  # noqa: E402
from common.permissions import IsAdmin, IsCustomer, IsSupplier  # noqa: E402
from event_requests.models import Connection, EventRequest, Lead  # noqa: E402
from events.models import Category, City, EventType, State  # noqa: E402
from listings.models import Listing  # noqa: E402
from notifications.models import Notification  # noqa: E402
from payments.models import PaymentOrder  # noqa: E402
from subscriptions.models import SubscriptionPlan, SupplierSubscription  # noqa: E402
from subscriptions.services import activate_subscription  # noqa: E402

PASSWORD = "Str0ng!Passw0rd"
API = "/api/v1"
KEY_SECRET = "test_key_secret"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n"

TEST_MEDIA_ROOT = tempfile.mkdtemp(prefix="event_test_media_")
LOCAL_STORAGE = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": TEST_MEDIA_ROOT, "base_url": "/media/", "allow_overwrite": True},
    },
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def get_state(code="MH", name="Maharashtra", gst_code="27"):
    """Batch 7: a city belongs to a State row (location master)."""
    return State.objects.get_or_create(code=code, defaults={"name": name, "gst_code": gst_code})[0]

def make_user(email, role=User.Role.CUSTOMER, **extra):
    return User.objects.create_user(email=email, password=PASSWORD, role=role, **extra)


def make_admin(email="admin@test.com"):
    return User.objects.create_superuser(email=email, password=PASSWORD)


def make_supplier(email="supplier@test.com", name="Shree Photo", status=SupplierProfile.ApprovalStatus.APPROVED):
    user = make_user(email, role=User.Role.SUPPLIER, phone="+919800000000")
    profile = SupplierProfile.objects.create(user=user, business_name=name, approval_status=status)
    return user, profile


def make_plan(name="Gold", months=3, price="1299.00", limit=5):
    return SubscriptionPlan.objects.create(
        name=name, duration_months=months, price=Decimal(price), max_active_listings=limit
    )


def otp_token_for(client, email):
    """Batch 9 sign-up: send OTP -> verify OTP -> otp_token for register."""
    import re

    sent = client.post(f"{API}/auth/register/otp/send/", {"email": email}, format="json")
    assert sent.status_code == 200, sent.data
    code = re.search(r"code is (\d+)", mail.outbox[-1].body).group(1)
    verified = client.post(f"{API}/auth/register/otp/verify/", {"email": email, "otp": code}, format="json")
    assert verified.status_code == 200, verified.data
    return verified.data["otp_token"]


def login(email, password=PASSWORD):
    client = APIClient()
    response = client.post(f"{API}/auth/login/", {"email": email, "password": password}, format="json")
    assert response.status_code == 200, response.data
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
    return client


def client_for(user):
    return login(user.email)


def read_csv(response):
    text = b"".join(response.streaming_content).decode("utf-8")
    assert text.startswith("﻿"), "CSV must start with a BOM for Excel"
    return list(csv.reader(io.StringIO(text[1:])))


_orders = [0]


def fake_create_order(*, amount_paise, currency, receipt, notes):
    _orders[0] += 1
    return {"id": f"order_FLOW{_orders[0]}", "amount": amount_paise, "currency": currency}


@override_settings(STORAGES=LOCAL_STORAGE, MEDIA_ROOT=TEST_MEDIA_ROOT)
class BaseTest(TestCase):
    def setUp(self):
        cache.clear()
        self.admin_user = make_admin()
        self.admin = client_for(self.admin_user)


# ===========================================================================
# 1. Dashboard and reports
# ===========================================================================

class DashboardAndReportTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.supplier_user, self.supplier = make_supplier()
        make_supplier("pending@test.com", name="Pending Co", status=SupplierProfile.ApprovalStatus.PENDING)
        self.customer_user = make_user("customer@test.com")
        self.plan = make_plan()
        self.pune = City.objects.create(name="Pune", state=get_state())
        self.marriage = EventType.objects.create(name="Marriage")
        self.photography = Category.objects.create(name="Photography")

    def paid_order(self, amount="1299.00", when=None):
        order = PaymentOrder.objects.create(
            supplier=self.supplier, plan=self.plan, plan_name=self.plan.name, duration_months=3,
            amount=Decimal(amount), razorpay_order_id=f"order_{PaymentOrder.objects.count() + 1}",
            status=PaymentOrder.Status.PAID, paid_at=when or timezone.now(),
        )
        return order

    def submitted_request(self, first_response_hours=None):
        now = timezone.now()
        event_request = EventRequest.objects.create(
            customer=self.customer_user, event_type=self.marriage, city=self.pune,
            event_date=timezone.localdate() + timedelta(days=30), status=EventRequest.Status.SUBMITTED,
            submitted_at=now,
            first_response_at=now + timedelta(hours=first_response_hours) if first_response_hours else None,
        )
        event_request.items.create(category=self.photography)
        return event_request

    def test_dashboard(self):
        self.paid_order()
        self.submitted_request()
        response = self.admin.get(f"{API}/admin/dashboard/")
        self.assertEqual(response.status_code, 200)
        data = response.data
        self.assertEqual(data["to_do"]["suppliers_to_review"], 1)
        self.assertEqual(data["to_do"]["new_requests"], 1)
        self.assertEqual(data["to_do"]["unassigned_requests"], 1)
        self.assertEqual(data["users"]["customers"], 1)
        self.assertEqual(data["suppliers"]["APPROVED"], 1)
        self.assertEqual(data["revenue"]["today"], "1299.00")
        self.assertEqual(data["revenue"]["total_online"], "1299.00")
        self.assertNotIn("DRAFT", data["requests"])

    def test_revenue_report_online_and_manual(self):
        self.paid_order("1000.00")
        self.paid_order("500.00", when=timezone.now() - timedelta(days=40))
        activate_subscription(
            supplier=self.supplier, plan=make_plan(name="Basic", price="300.00"),
            source=SupplierSubscription.Source.MANUAL,
        )
        everything = self.admin.post(f"{API}/admin/reports/revenue/", {"group_by": "month"}, format="json")
        self.assertEqual(everything.status_code, 200, everything.data)
        self.assertEqual(everything.data["total"], "1800.00")
        self.assertEqual(everything.data["total_manual"], "300.00")
        self.assertEqual(everything.data["count"], 3)
        self.assertEqual(sum(Decimal(row["total"]) for row in everything.data["rows"]), Decimal("1800.00"))
        self.assertEqual({plan["plan_name"] for plan in everything.data["by_plan"]}, {"Gold", "Basic"})

        today = timezone.localdate().isoformat()
        only_today = self.admin.post(
            f"{API}/admin/reports/revenue/", {"date_from": today, "date_to": today, "group_by": "day"}, format="json"
        )
        self.assertEqual(only_today.data["total"], "1300.00")
        self.assertEqual(only_today.data["rows"][0]["period"], today)

    def test_revenue_report_rejects_backwards_dates(self):
        response = self.admin.post(
            f"{API}/admin/reports/revenue/", {"date_from": "2026-05-02", "date_to": "2026-05-01"}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_requests_report(self):
        first = self.submitted_request(first_response_hours=2)
        self.submitted_request(first_response_hours=4)
        listing = Listing.objects.create(
            supplier=self.supplier, category=self.photography, title="Photos", price=Decimal("1000"),
            status=Listing.Status.APPROVED,
        )
        item = first.items.get()
        lead = Lead.objects.create(
            request_item=item, supplier=self.supplier, listing=listing, status=Lead.Status.QUOTED,
            expires_at=timezone.now() + timedelta(days=1),
        )
        Connection.objects.create(request=first, request_item=item, supplier=self.supplier, lead=lead)

        response = self.admin.post(f"{API}/admin/reports/requests/", {}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["total"], 2)
        self.assertEqual(response.data["connected_requests"], 1)
        self.assertEqual(response.data["connection_rate_percent"], 50.0)
        self.assertEqual(response.data["avg_first_response_hours"], 3.0)
        self.assertEqual(response.data["by_city"][0], {"city__name": "Pune", "total": 2})
        self.assertEqual(response.data["leads"]["sent"], 1)
        self.assertEqual(response.data["leads"]["answer_rate_percent"], 100.0)

        suppliers = self.admin.post(f"{API}/admin/reports/suppliers/", {}, format="json")
        row = suppliers.data["results"][0]
        self.assertEqual(row["business_name"], "Shree Photo")
        self.assertEqual(row["leads_received"], 1)
        self.assertEqual(row["leads_won"], 1)
        self.assertEqual(row["connections"], 1)

    def test_reports_are_admin_only(self):
        supplier = client_for(self.supplier_user)
        self.assertEqual(supplier.get(f"{API}/admin/dashboard/").status_code, 403)
        self.assertEqual(supplier.post(f"{API}/admin/reports/revenue/", {}, format="json").status_code, 403)
        self.assertEqual(APIClient().get(f"{API}/admin/dashboard/").status_code, 401)


# ===========================================================================
# 2. CSV exports
# ===========================================================================

class ExportTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.supplier_user, self.supplier = make_supplier(name="=HYPERLINK(\"http://evil\")")
        make_user("customer@test.com", phone="+919811111111")

    def test_users_export(self):
        response = self.admin.post(f"{API}/admin/exports/users/", {"role": "CUSTOMER"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn('attachment; filename="users-', response["Content-Disposition"])
        rows = read_csv(response)
        self.assertEqual(rows[0][:3], ["id", "email", "phone"])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][1], "customer@test.com")
        self.assertTrue(AuditLog.objects.filter(action="export.csv").exists())

    def test_formula_cells_are_neutralised(self):
        rows = read_csv(self.admin.post(f"{API}/admin/exports/suppliers/", {}, format="json"))
        self.assertTrue(rows[1][1].startswith("'="))
        self.assertEqual(safe_cell("-12.5"), "-12.5")  # real numbers stay numbers
        self.assertEqual(safe_cell("@SUM(A1)"), "'@SUM(A1)")

    def test_every_export_works(self):
        for name in ("users", "suppliers", "payments", "requests", "audit-logs"):
            response = self.admin.post(f"{API}/admin/exports/{name}/", {}, format="json")
            self.assertEqual(response.status_code, 200, name)
            self.assertGreaterEqual(len(read_csv(response)), 1, name)

    def test_exports_are_admin_only(self):
        response = client_for(self.supplier_user).post(f"{API}/admin/exports/users/", {}, format="json")
        self.assertEqual(response.status_code, 403)


# ===========================================================================
# 3. Swagger / OpenAPI
# ===========================================================================

class ApiDocsTests(BaseTest):
    def test_schema_builds_with_request_bodies(self):
        from drf_spectacular.drainage import GENERATOR_STATS
        from drf_spectacular.generators import SchemaGenerator

        GENERATOR_STATS.reset()
        schema = SchemaGenerator().get_schema(request=None, public=True)
        self.assertGreater(len(schema["paths"]), 120)
        self.assertEqual(GENERATOR_STATS._warn_cache, {}, "schema warnings")
        self.assertEqual(GENERATOR_STATS._error_cache, {}, "schema errors")

        send = schema["paths"]["/api/v1/admin/requests/send-to-suppliers/"]["post"]
        body = send["requestBody"]["content"]["application/json"]["schema"]["$ref"].split("/")[-1]
        self.assertIn("listing_ids", schema["components"]["schemas"][body]["properties"])
        self.assertEqual(send["tags"], ["Admin #A · event_requests"])

        login_op = schema["paths"]["/api/v1/auth/login/"]["post"]
        self.assertIn("requestBody", login_op)
        self.assertIn("jwtAuth", schema["components"]["securitySchemes"])


# ===========================================================================
# 4. Security checks over the whole API
# ===========================================================================

def all_api_views():
    """(url, view class, initkwargs) for every API URL."""
    found = []

    def walk(patterns, prefix=""):
        for pattern in patterns:
            if isinstance(pattern, URLResolver):
                walk(pattern.url_patterns, prefix + str(pattern.pattern))
            elif isinstance(pattern, URLPattern):
                view = pattern.callback
                view_class = getattr(view, "view_class", None) or getattr(view, "cls", None)
                found.append((prefix + str(pattern.pattern), view_class, getattr(view, "view_initkwargs", {})))

    walk(get_resolver().url_patterns)
    return [row for row in found if row[0].startswith("api/v1/")]


PUBLIC_URLS = {
    "api/v1/health/",
    "api/v1/auth/register/customer/",
    "api/v1/auth/register/supplier/",
    "api/v1/auth/register/otp/send/",
    "api/v1/auth/register/otp/verify/",
    "api/v1/auth/login/",
    "api/v1/auth/token/refresh/",
    "api/v1/auth/password/forgot/",
    "api/v1/auth/password/reset/",
    "api/v1/payments/razorpay/webhook/",
}


class SecurityTests(BaseTest):
    def test_no_ids_in_any_url(self):
        for url, _, _ in all_api_views():
            self.assertNotIn("<", url, f"{url} has a parameter in the URL")

    def test_role_prefixes_use_the_right_permission(self):
        expected = {"admin/": IsAdmin, "supplier/": IsSupplier, "customer/": IsCustomer}
        checked = 0
        for url, view_class, initkwargs in all_api_views():
            permissions = initkwargs.get("permission_classes") or view_class.permission_classes
            for prefix, permission in expected.items():
                if url.startswith("api/v1/" + prefix):
                    self.assertIn(permission, permissions, url)
                    checked += 1
        self.assertGreater(checked, 80)

    def test_only_known_urls_are_public(self):
        public = set()
        for url, view_class, initkwargs in all_api_views():
            permissions = initkwargs.get("permission_classes") or view_class.permission_classes
            if any(permission is AllowAny for permission in permissions):
                public.add(url)
        browse_and_catalog = {url for url in public if url.startswith(("api/v1/browse/", "api/v1/catalog/"))}
        self.assertEqual(public - browse_and_catalog, PUBLIC_URLS)

    def test_tampered_or_blocked_tokens_are_refused(self):
        user = make_user("person@test.com")
        api = client_for(user)
        self.assertEqual(api.get(f"{API}/auth/me/").status_code, 200)

        token = api._credentials["HTTP_AUTHORIZATION"]
        tampered = APIClient()
        tampered.credentials(HTTP_AUTHORIZATION=token[:-3] + ("aaa" if not token.endswith("aaa") else "bbb"))
        self.assertEqual(tampered.get(f"{API}/auth/me/").status_code, 401)

        self.admin.post(f"{API}/admin/users/block/", {"id": user.id, "reason": "Spam"}, format="json")
        self.assertEqual(api.get(f"{API}/auth/me/").status_code, 401)

    def test_security_headers(self):
        response = APIClient().get(f"{API}/health/")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response["X-Frame-Options"], "DENY")

    def test_weak_secret_key_stops_production_start(self):
        env = {**os.environ, "DJANGO_DEBUG": "false", "DJANGO_SECRET_KEY": "change-me-to-a-long-random-string"}
        result = subprocess.run(
            [sys.executable, "-c", "import django, os; os.environ.setdefault('DJANGO_SETTINGS_MODULE', "
                                   "'config.settings'); django.setup()"],
            cwd=BASE_DIR, env=env, capture_output=True, text=True, timeout=120,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DJANGO_SECRET_KEY is too weak", result.stderr)

    def test_deploy_checks_pass_with_production_settings(self):
        env = {
            **os.environ, "DJANGO_DEBUG": "false", "DJANGO_SECRET_KEY": "k" * 30 + "Zx9-Q" * 8,
            "EMAIL_MODE": "smtp", "DJANGO_ALLOWED_HOSTS": "api.example.com",
        }
        result = subprocess.run(
            [sys.executable, "manage.py", "check", "--deploy", "--fail-level", "WARNING"],
            cwd=BASE_DIR, env=env, capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_login_is_rate_limited(self):
        make_user("person@test.com")
        codes = [
            APIClient().post(f"{API}/auth/login/", {"email": "person@test.com", "password": "wrong"}, format="json")
            .status_code
            for _ in range(12)
        ]
        self.assertIn(429, codes)


# ===========================================================================
# 5. Full flow through the APIs
# ===========================================================================

@override_settings(RAZORPAY_KEY_ID="rzp_test_key", RAZORPAY_KEY_SECRET=KEY_SECRET)
class FullFlowTest(BaseTest):
    def test_everything_end_to_end(self):
        # --- Admin sets up the catalog and a plan -------------------------
        category = self.admin.post(
            f"{API}/admin/catalog/categories/create/", {"name": "Photography"}, format="json"
        ).data
        event_type = self.admin.post(
            f"{API}/admin/catalog/event-types/create/", {"name": "Marriage"}, format="json"
        ).data
        city = self.admin.post(
            f"{API}/admin/catalog/cities/create/", {"name": "Pune", "state_id": get_state().id}, format="json"
        ).data
        plan = self.admin.post(
            f"{API}/admin/subscriptions/plans/create/",
            {"name": "Gold", "duration_months": 3, "price": "1299.00", "max_active_listings": 5},
            format="json",
        ).data
        self.assertTrue(all(item.get("id") for item in (category, event_type, city, plan)))

        # --- Supplier registers, fills profile, uploads KYC ---------------
        anon = APIClient()
        registered = anon.post(
            f"{API}/auth/register/supplier/",
            {"email": "studio@test.com", "password": PASSWORD, "phone": "+919822222222",
             "otp_token": otp_token_for(anon, "studio@test.com")},
            format="json",
        )
        self.assertEqual(registered.status_code, 201, registered.data)
        supplier = login("studio@test.com")
        profile = supplier.post(
            f"{API}/supplier/profile/",
            {"business_name": "Shree Studio", "city_id": city["id"], "pincode": "411045"}, format="json"
        )
        self.assertEqual(profile.status_code, 201, profile.data)
        kyc = supplier.post(
            f"{API}/supplier/kyc-documents/upload/",
            {"document_type": "ID_PROOF", "file": SimpleUploadedFile("pan.pdf", PDF_BYTES, "application/pdf")},
            format="multipart",
        )
        self.assertEqual(kyc.status_code, 201, kyc.data)

        # --- Admin approves the supplier ----------------------------------
        approve = self.admin.post(f"{API}/admin/suppliers/approve/", {"id": profile.data["id"]}, format="json")
        self.assertEqual(approve.status_code, 200, approve.data)

        # --- Supplier pays for a plan (Razorpay faked) --------------------
        with mock.patch("payments.razorpay.create_order", side_effect=fake_create_order):
            order = supplier.post(f"{API}/supplier/payments/create-order/", {"plan_id": plan["id"]}, format="json")
        self.assertEqual(order.status_code, 201, order.data)
        order_id = order.data["checkout"]["order_id"]
        signature = hmac.new(KEY_SECRET.encode(), f"{order_id}|pay_FLOW1".encode(), hashlib.sha256).hexdigest()
        verify = supplier.post(
            f"{API}/supplier/payments/verify/",
            {"razorpay_order_id": order_id, "razorpay_payment_id": "pay_FLOW1", "razorpay_signature": signature},
            format="json",
        )
        self.assertEqual(verify.data["status"], "PAID", verify.data)
        self.assertTrue(supplier.get(f"{API}/supplier/subscription/").data["has_active_plan"])

        # --- Supplier lists a service, admin approves it ------------------
        listing = supplier.post(
            f"{API}/supplier/listings/create/",
            {"category_id": category["id"], "title": "Wedding Photography", "price": "25000.00",
             "price_unit": "PER_EVENT", "event_type_ids": [event_type["id"]], "city_ids": [city["id"]]},
            format="json",
        ).data
        supplier.post(
            f"{API}/supplier/listings/media/upload/",
            {"listing_id": listing["id"], "file": SimpleUploadedFile("cover.png", PNG_BYTES, "image/png")},
            format="multipart",
        )
        self.assertEqual(supplier.post(f"{API}/supplier/listings/submit/", {"id": listing["id"]}, format="json")
                         .status_code, 200)
        self.assertEqual(self.admin.post(f"{API}/admin/listings/approve/", {"id": listing["id"]}, format="json")
                         .status_code, 200)

        # --- Customer registers and browses ------------------------------
        anon.post(
            f"{API}/auth/register/customer/",
            {"email": "asha@test.com", "password": PASSWORD, "full_name": "Asha", "phone": "+919811111111",
             "otp_token": otp_token_for(anon, "asha@test.com")},
            format="json",
        )
        customer = login("asha@test.com")
        found = APIClient().post(f"{API}/browse/listings/search/", {"category_id": category["id"]}, format="json")
        self.assertEqual(found.data["count"], 1, found.data)

        # --- Customer builds and submits an event request -----------------
        event_request = customer.post(
            f"{API}/customer/requests/create/",
            {"event_type_id": event_type["id"], "city_id": city["id"], "guest_count": 300, "venue_pincode": "411045",
             "event_date": (timezone.localdate() + timedelta(days=45)).isoformat(), "budget": "300000.00"},
            format="json",
        ).data
        item = customer.post(
            f"{API}/customer/requests/items/add/",
            {"request_id": event_request["id"], "category_id": category["id"], "preferred_listing_id": listing["id"]},
            format="json",
        ).data["items"][0]
        submitted = customer.post(f"{API}/customer/requests/submit/", {"id": event_request["id"]}, format="json")
        self.assertEqual(submitted.data["status"], "SUBMITTED")

        # --- Admin matches and sends the lead ----------------------------
        suggestions = self.admin.post(
            f"{API}/admin/requests/suggest-suppliers/", {"item_id": item["id"]}, format="json"
        ).data
        self.assertEqual([row["listing_id"] for row in suggestions], [listing["id"]])
        sent = self.admin.post(
            f"{API}/admin/requests/send-to-suppliers/",
            {"item_id": item["id"], "listing_ids": [listing["id"]], "message": "Please quote"},
            format="json",
        )
        lead_id = sent.data["created_lead_ids"][0]

        # --- Supplier quotes, admin connects ------------------------------
        quote = supplier.post(f"{API}/supplier/leads/quote/", {"id": lead_id, "quoted_price": "24000.00"},
                              format="json")
        self.assertEqual(quote.data["status"], "QUOTED")
        connect = self.admin.post(f"{API}/admin/requests/connect/", {"lead_id": lead_id}, format="json")
        self.assertEqual(connect.status_code, 201, connect.data)

        # --- Customer sees the supplier, confirms; job done; completed ----
        detail = customer.post(f"{API}/customer/requests/detail/", {"id": event_request["id"]}, format="json").data
        self.assertEqual(detail["connections"][0]["supplier"]["email"], "studio@test.com")
        self.assertEqual(customer.post(f"{API}/customer/requests/confirm/", {"id": event_request["id"]},
                                       format="json").data["status"], "CONFIRMED")
        self.assertEqual(supplier.post(f"{API}/supplier/leads/mark-done/", {"id": lead_id}, format="json")
                         .status_code, 200)
        completed = self.admin.post(
            f"{API}/admin/requests/change-status/", {"id": event_request["id"], "status": "COMPLETED"}, format="json"
        )
        self.assertEqual(completed.data["status"], "COMPLETED")

        # --- Everyone was told, and the numbers add up --------------------
        supplier_kinds = set(Notification.objects.filter(user__email="studio@test.com").values_list("kind", flat=True))
        self.assertTrue({"supplier.approve", "payment.success", "listing.approved", "lead.new",
                         "lead.connected"} <= supplier_kinds, supplier_kinds)
        customer_kinds = set(Notification.objects.filter(user__email="asha@test.com").values_list("kind", flat=True))
        self.assertTrue({"request.status", "request.connected"} <= customer_kinds, customer_kinds)
        self.assertGreater(customer.get(f"{API}/customer/notifications/unread-count/").data["unread_count"], 0)

        dashboard = self.admin.get(f"{API}/admin/dashboard/").data
        self.assertEqual(dashboard["revenue"]["total_online"], "1299.00")
        self.assertEqual(dashboard["requests"]["COMPLETED"], 1)
        self.assertEqual(dashboard["listings"]["live"], 1)
        report = self.admin.post(f"{API}/admin/reports/requests/", {}, format="json").data
        self.assertEqual(report["connection_rate_percent"], 100.0)
        invoice = supplier.post(f"{API}/supplier/payments/invoice/", {"id": verify.data["id"]}, format="json")
        self.assertEqual(invoice.data["buyer"]["business_name"], "Shree Studio")
        self.assertGreater(AuditLog.objects.count(), 8)


# ===========================================================================
# Runner
# ===========================================================================

def run():
    import logging

    from django.test.runner import DiscoverRunner

    for name in ("django.request", "payments", "celery", "kombu"):
        logging.getLogger(name).setLevel(logging.CRITICAL)  # hide expected warnings
    keepdb = "--keepdb" in sys.argv
    runner = DiscoverRunner(verbosity=2, interactive=False, keepdb=keepdb)
    suite = unittest.TestLoader().loadTestsFromModule(sys.modules[__name__])

    runner.setup_test_environment()
    old_config = runner.setup_databases()
    try:
        result = runner.run_suite(suite)
    finally:
        runner.teardown_databases(old_config)
        runner.teardown_test_environment()
        shutil.rmtree(TEST_MEDIA_ROOT, ignore_errors=True)

    failed = len(result.failures) + len(result.errors)
    print("\n" + "=" * 60)
    print(f"BATCH 5 RESULT: {result.testsRun - failed}/{result.testsRun} passed")
    print("ALL TESTS PASSED" if failed == 0 else f"{failed} TEST(S) FAILED - paste this output back")
    print("=" * 60)
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    run()
