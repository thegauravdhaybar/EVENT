"""
Batch 4 tests: Razorpay payments (create order, verify, webhook, invoices),
notifications (in-app, email, devices, broadcast, hooks in earlier flows) and
scheduled jobs (reminders, expiry) running without Redis.

Run from the project folder (where manage.py is):

    python scripts/test_batch_4.py

It creates a separate MySQL test database (test_<DB_NAME>), runs every test,
deletes the test database and prints a summary. Your real data is not touched.
Razorpay is never called: the "create order" call is replaced by a fake one,
and signatures are made with test secrets.
"""
import hashlib
import hmac
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest import mock

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.core import mail  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import TestCase, override_settings  # noqa: E402
from django.utils import timezone  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from accounts.models import CustomerProfile, SupplierProfile, User  # noqa: E402
from adminpanel.models import AuditLog  # noqa: E402
from event_requests.models import Lead  # noqa: E402
from events.models import Category, EventType  # noqa: E402
from locations.models import City, State  # noqa: E402
from listings.models import Listing  # noqa: E402
from notifications.models import DeviceToken, Notification  # noqa: E402
from payments import razorpay  # noqa: E402
from payments.models import PaymentOrder, WebhookEvent  # noqa: E402
from subscriptions.models import SubscriptionPlan, SubscriptionReminder, SupplierSubscription  # noqa: E402
from subscriptions.services import activate_subscription, get_current_subscription  # noqa: E402

PASSWORD = "Str0ng!Passw0rd"
API = "/api/v1"
KEY_ID = "rzp_test_key"
KEY_SECRET = "test_key_secret"
WEBHOOK_SECRET = "test_webhook_secret"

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


def make_supplier(email="supplier@test.com", status=SupplierProfile.ApprovalStatus.APPROVED, name="Shree Photo"):
    user = make_user(email, role=User.Role.SUPPLIER, phone="+919800000000")
    profile = SupplierProfile.objects.create(user=user, business_name=name, approval_status=status)
    return user, profile


def make_plan(name="Gold", months=3, price="1299.00", limit=5):
    return SubscriptionPlan.objects.create(
        name=name, duration_months=months, price=Decimal(price), max_active_listings=limit
    )


def client_for(user):
    client = APIClient()
    response = client.post(f"{API}/auth/login/", {"email": user.email, "password": PASSWORD}, format="json")
    assert response.status_code == 200, response.data
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
    return client


def sign(secret, message):
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def payment_signature(order_id, payment_id):
    return sign(KEY_SECRET, f"{order_id}|{payment_id}".encode())


REAL_CREATE_ORDER = razorpay.create_order
_order_counter = [0]


def fake_create_order(*, amount_paise, currency, receipt, notes):
    """Stands in for the real Razorpay call."""
    _order_counter[0] += 1
    return {"id": f"order_TEST{_order_counter[0]}", "amount": amount_paise, "currency": currency, "status": "created"}


@override_settings(
    STORAGES=LOCAL_STORAGE,
    MEDIA_ROOT=TEST_MEDIA_ROOT,
    RAZORPAY_KEY_ID=KEY_ID,
    RAZORPAY_KEY_SECRET=KEY_SECRET,
    RAZORPAY_WEBHOOK_SECRET=WEBHOOK_SECRET,
    NOTIFICATION_EMAILS=True,
    FCM_CREDENTIALS_FILE="",
)
class BaseTest(TestCase):
    def setUp(self):
        cache.clear()
        self.admin_user = make_admin()
        self.admin = client_for(self.admin_user)
        self.supplier_user, self.supplier_profile = make_supplier()
        self.supplier = client_for(self.supplier_user)
        self.plan = make_plan()
        patcher = mock.patch("payments.razorpay.create_order", side_effect=fake_create_order)
        self.fake_razorpay = patcher.start()
        self.addCleanup(patcher.stop)

    def create_order(self, plan=None, api=None):
        response = (api or self.supplier).post(
            f"{API}/supplier/payments/create-order/", {"plan_id": (plan or self.plan).id}, format="json"
        )
        assert response.status_code == 201, response.data
        return response.data

    def verify(self, order_id, payment_id="pay_TEST1", signature=None, api=None):
        return (api or self.supplier).post(
            f"{API}/supplier/payments/verify/",
            {
                "razorpay_order_id": order_id,
                "razorpay_payment_id": payment_id,
                "razorpay_signature": signature or payment_signature(order_id, payment_id),
            },
            format="json",
        )

    def webhook(self, event, payload, event_id="evt_1", secret=WEBHOOK_SECRET):
        body = json.dumps({"event": event, "payload": payload, "created_at": 1700000000}).encode()
        return APIClient().post(
            f"{API}/payments/razorpay/webhook/",
            data=body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=sign(secret, body),
            HTTP_X_RAZORPAY_EVENT_ID=event_id,
        )

    @staticmethod
    def captured(order_id, payment_id="pay_TEST1", amount=129900):
        return {"payment": {"entity": {"id": payment_id, "order_id": order_id, "amount": amount, "status": "captured"}}}


# ===========================================================================
# 1. Create order
# ===========================================================================

class CreateOrderTests(BaseTest):
    def test_amount_comes_from_the_plan(self):
        response = self.supplier.post(
            f"{API}/supplier/payments/create-order/", {"plan_id": self.plan.id, "amount": 1}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.data)
        checkout = response.data["checkout"]
        self.assertEqual(checkout["key"], KEY_ID)
        self.assertEqual(checkout["amount"], 129900)  # paise, from the plan, not from the app
        self.assertEqual(checkout["currency"], "INR")
        self.assertEqual(checkout["prefill"]["email"], "supplier@test.com")
        self.assertEqual(response.data["payment"]["status"], PaymentOrder.Status.CREATED)
        self.assertEqual(self.fake_razorpay.call_args.kwargs["amount_paise"], 129900)

        order = PaymentOrder.objects.get()
        self.assertEqual(order.amount, Decimal("1299.00"))
        self.assertEqual(order.plan_name, "Gold")

    def test_not_configured_gives_503(self):
        self.fake_razorpay.side_effect = razorpay.PaymentsNotConfigured()
        response = self.supplier.post(f"{API}/supplier/payments/create-order/", {"plan_id": self.plan.id}, format="json")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(PaymentOrder.objects.count(), 0)

    def test_real_create_order_refuses_without_keys(self):
        with override_settings(RAZORPAY_KEY_ID="", RAZORPAY_KEY_SECRET=""):
            with self.assertRaises(razorpay.PaymentsNotConfigured):
                REAL_CREATE_ORDER(amount_paise=100, currency="INR", receipt="r", notes={})

    def test_razorpay_down_gives_502(self):
        self.fake_razorpay.side_effect = razorpay.RazorpayError()
        response = self.supplier.post(f"{API}/supplier/payments/create-order/", {"plan_id": self.plan.id}, format="json")
        self.assertEqual(response.status_code, 502)
        self.assertEqual(PaymentOrder.objects.count(), 0)

    def test_unapproved_supplier_cannot_pay(self):
        user, _ = make_supplier("pending@test.com", status=SupplierProfile.ApprovalStatus.PENDING)
        response = client_for(user).post(
            f"{API}/supplier/payments/create-order/", {"plan_id": self.plan.id}, format="json"
        )
        self.assertEqual(response.status_code, 409)

    def test_inactive_plan_and_roles(self):
        self.plan.is_active = False
        self.plan.save()
        response = self.supplier.post(f"{API}/supplier/payments/create-order/", {"plan_id": self.plan.id}, format="json")
        self.assertEqual(response.status_code, 404)
        customer = client_for(make_user("customer@test.com"))
        self.assertEqual(
            customer.post(f"{API}/supplier/payments/create-order/", {"plan_id": self.plan.id}, format="json").status_code,
            403,
        )


# ===========================================================================
# 2. Verify (app) and webhook (Razorpay)
# ===========================================================================

class VerifyAndWebhookTests(BaseTest):
    def test_verify_activates_plan_once(self):
        order_id = self.create_order()["checkout"]["order_id"]
        with self.captureOnCommitCallbacks(execute=True):
            response = self.verify(order_id)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], PaymentOrder.Status.PAID)
        self.assertTrue(response.data["invoice_number"].startswith("INV-"))

        subscription = get_current_subscription(self.supplier_profile)
        self.assertIsNotNone(subscription)
        self.assertEqual(subscription.source, SupplierSubscription.Source.PAYMENT)
        self.assertEqual(subscription.price_paid, Decimal("1299.00"))

        # Notification + email to the supplier.
        self.assertTrue(Notification.objects.filter(user=self.supplier_user, kind="payment.success").exists())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Payment received", mail.outbox[0].subject)

        again = self.verify(order_id)
        self.assertEqual(again.status_code, 200)
        self.assertEqual(SupplierSubscription.objects.filter(supplier=self.supplier_profile).count(), 1)

    def test_bad_signature_is_refused(self):
        order_id = self.create_order()["checkout"]["order_id"]
        response = self.verify(order_id, signature="0" * 64)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(PaymentOrder.objects.get().status, PaymentOrder.Status.CREATED)
        self.assertIsNone(get_current_subscription(self.supplier_profile))

    def test_cannot_verify_someone_elses_order(self):
        order_id = self.create_order()["checkout"]["order_id"]
        other_user, _ = make_supplier("other@test.com", name="Other")
        response = self.verify(order_id, api=client_for(other_user))
        self.assertEqual(response.status_code, 404)

    def test_webhook_needs_valid_signature(self):
        order_id = self.create_order()["checkout"]["order_id"]
        response = self.webhook("payment.captured", self.captured(order_id), secret="wrong")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(PaymentOrder.objects.get().status, PaymentOrder.Status.CREATED)

    def test_webhook_activates_and_verify_after_changes_nothing(self):
        order_id = self.create_order()["checkout"]["order_id"]
        response = self.webhook("payment.captured", self.captured(order_id))
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["result"], "activated")

        order = PaymentOrder.objects.get()
        self.assertEqual(order.status, PaymentOrder.Status.PAID)
        self.assertEqual(order.confirmed_by, PaymentOrder.ConfirmedBy.WEBHOOK)

        verify = self.verify(order_id)
        self.assertEqual(verify.status_code, 200)
        self.assertEqual(SupplierSubscription.objects.filter(supplier=self.supplier_profile).count(), 1)

    def test_webhook_resend_is_ignored(self):
        order_id = self.create_order()["checkout"]["order_id"]
        self.webhook("payment.captured", self.captured(order_id), event_id="evt_same")
        again = self.webhook("payment.captured", self.captured(order_id), event_id="evt_same")
        self.assertEqual(again.data["status"], "duplicate")
        self.assertEqual(WebhookEvent.objects.count(), 1)

        other_event = self.webhook("order.paid", self.captured(order_id), event_id="evt_other")
        self.assertEqual(other_event.data["result"], "already paid")
        self.assertEqual(SupplierSubscription.objects.filter(supplier=self.supplier_profile).count(), 1)

    def test_webhook_amount_mismatch_does_not_activate(self):
        order_id = self.create_order()["checkout"]["order_id"]
        self.webhook("payment.captured", self.captured(order_id, amount=100))
        self.assertEqual(PaymentOrder.objects.get().status, PaymentOrder.Status.CREATED)
        self.assertIsNone(get_current_subscription(self.supplier_profile))

    def test_failed_then_paid(self):
        order_id = self.create_order()["checkout"]["order_id"]
        failed = {"payment": {"entity": {"id": "pay_F", "order_id": order_id, "error_description": "Card declined"}}}
        self.webhook("payment.failed", failed, event_id="evt_f")
        order = PaymentOrder.objects.get()
        self.assertEqual(order.status, PaymentOrder.Status.FAILED)
        self.assertEqual(order.failure_reason, "Card declined")

        # The supplier tries again on the same order and succeeds.
        self.assertEqual(self.verify(order_id, payment_id="pay_OK").status_code, 200)
        self.assertEqual(PaymentOrder.objects.get().status, PaymentOrder.Status.PAID)

    def test_unknown_order_is_ignored(self):
        response = self.webhook("payment.captured", self.captured("order_UNKNOWN"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["result"], "unknown order")

    def test_renewal_starts_after_current_plan(self):
        first = activate_subscription(
            supplier=self.supplier_profile, plan=make_plan(name="Basic", months=1, price="499.00"),
            source=SupplierSubscription.Source.MANUAL,
        )
        order_id = self.create_order()["checkout"]["order_id"]
        self.verify(order_id)
        renewal = PaymentOrder.objects.get().subscription
        self.assertEqual(renewal.starts_at, first.expires_at)


# ===========================================================================
# 3. History, invoices, admin
# ===========================================================================

class HistoryAndAdminTests(BaseTest):
    def pay(self):
        order_id = self.create_order()["checkout"]["order_id"]
        self.verify(order_id)
        return PaymentOrder.objects.get(razorpay_order_id=order_id)

    def test_supplier_history_and_invoice(self):
        paid = self.pay()
        self.create_order()  # an unpaid one

        history = self.supplier.post(f"{API}/supplier/payments/search/", {}, format="json")
        self.assertEqual(history.data["count"], 2)
        only_paid = self.supplier.post(f"{API}/supplier/payments/search/", {"status": "PAID"}, format="json")
        self.assertEqual(only_paid.data["count"], 1)

        invoice = self.supplier.post(f"{API}/supplier/payments/invoice/", {"id": paid.id}, format="json")
        self.assertEqual(invoice.status_code, 200, invoice.data)
        self.assertEqual(invoice.data["invoice_number"], paid.invoice_number)
        self.assertEqual(invoice.data["buyer"]["business_name"], "Shree Photo")
        self.assertEqual(invoice.data["amount"], "1299.00")

        unpaid = PaymentOrder.objects.exclude(pk=paid.pk).get()
        self.assertEqual(
            self.supplier.post(f"{API}/supplier/payments/invoice/", {"id": unpaid.id}, format="json").status_code, 404
        )

    def test_supplier_sees_only_own_payments(self):
        self.pay()
        other_user, _ = make_supplier("other@test.com", name="Other")
        response = client_for(other_user).post(f"{API}/supplier/payments/search/", {}, format="json")
        self.assertEqual(response.data["count"], 0)

    def test_admin_search_and_detail(self):
        paid = self.pay()
        by_name = self.admin.post(f"{API}/admin/payments/search/", {"search": "shree"}, format="json")
        self.assertEqual(by_name.status_code, 200)
        self.assertEqual(by_name.data["count"], 1)
        by_invoice = self.admin.post(f"{API}/admin/payments/search/", {"search": paid.invoice_number}, format="json")
        self.assertEqual(by_invoice.data["count"], 1)

        detail = self.admin.post(f"{API}/admin/payments/detail/", {"id": paid.id}, format="json")
        self.assertEqual(detail.data["business_name"], "Shree Photo")
        self.assertEqual(detail.data["invoice"]["invoice_number"], paid.invoice_number)

        self.assertEqual(self.supplier.post(f"{API}/admin/payments/search/", {}, format="json").status_code, 403)

    def test_expire_payment_orders_command(self):
        self.create_order()
        PaymentOrder.objects.update(created_at=timezone.now() - timedelta(hours=25))
        out = StringIO()
        call_command("expire_payment_orders", stdout=out)
        self.assertIn("Expired 1 order(s).", out.getvalue())
        self.assertEqual(PaymentOrder.objects.get().status, PaymentOrder.Status.EXPIRED)


# ===========================================================================
# 4. Notifications API
# ===========================================================================

class NotificationApiTests(BaseTest):
    def setUp(self):
        super().setUp()
        for number in range(3):
            Notification.objects.create(user=self.supplier_user, kind="test", title=f"Hello {number}")
        Notification.objects.create(user=self.admin_user, kind="test", title="Admin only")

    def test_list_count_and_mark_read(self):
        listing = self.supplier.post(f"{API}/supplier/notifications/search/", {}, format="json")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.data["count"], 3)
        self.assertEqual(listing.data["unread_count"], 3)

        first_id = listing.data["results"][0]["id"]
        marked = self.supplier.post(f"{API}/supplier/notifications/mark-read/", {"ids": [first_id]}, format="json")
        self.assertEqual(marked.data["marked"], 1)
        self.assertEqual(marked.data["unread_count"], 2)

        unread = self.supplier.post(f"{API}/supplier/notifications/search/", {"is_read": False}, format="json")
        self.assertEqual(unread.data["count"], 2)

        self.supplier.post(f"{API}/supplier/notifications/mark-read/", {"all": True}, format="json")
        count = self.supplier.get(f"{API}/supplier/notifications/unread-count/")
        self.assertEqual(count.data["unread_count"], 0)

    def test_mark_read_needs_ids_or_all(self):
        response = self.supplier.post(f"{API}/supplier/notifications/mark-read/", {}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_cannot_touch_other_users_notifications(self):
        admin_note = Notification.objects.get(user=self.admin_user)
        response = self.supplier.post(
            f"{API}/supplier/notifications/mark-read/", {"ids": [admin_note.id]}, format="json"
        )
        self.assertEqual(response.data["marked"], 0)
        self.assertFalse(Notification.objects.get(pk=admin_note.pk).is_read)

    def test_each_role_uses_its_own_prefix(self):
        customer = client_for(make_user("customer@test.com"))
        self.assertEqual(customer.post(f"{API}/customer/notifications/search/", {}, format="json").status_code, 200)
        self.assertEqual(customer.post(f"{API}/supplier/notifications/search/", {}, format="json").status_code, 403)
        self.assertEqual(self.admin.get(f"{API}/admin/notifications/unread-count/").data["unread_count"], 1)
        self.assertEqual(APIClient().get(f"{API}/customer/notifications/unread-count/").status_code, 401)

    def test_device_register_and_unregister(self):
        body = {"token": "fcm-token-1", "platform": "ANDROID"}
        self.assertEqual(
            self.supplier.post(f"{API}/supplier/notifications/devices/register/", body, format="json").status_code, 201
        )
        # Same phone, now logged in as another user: the token moves.
        customer_user = make_user("customer@test.com")
        client_for(customer_user).post(f"{API}/customer/notifications/devices/register/", body, format="json")
        self.assertEqual(DeviceToken.objects.get().user, customer_user)

        client_for(customer_user).post(
            f"{API}/customer/notifications/devices/unregister/", {"token": "fcm-token-1"}, format="json"
        )
        self.assertEqual(DeviceToken.objects.count(), 0)

    def test_broadcast_to_suppliers(self):
        make_user("customer@test.com")
        make_supplier("second@test.com", name="Second")
        response = self.admin.post(
            f"{API}/admin/notifications/broadcast/",
            {"audience": "SUPPLIER", "title": "Diwali offer", "body": "20% off plans"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["sent"], 2)
        self.assertEqual(Notification.objects.filter(kind="announcement").count(), 2)
        self.assertTrue(AuditLog.objects.filter(action="notification.broadcast").exists())
        self.assertEqual(
            self.supplier.post(f"{API}/admin/notifications/broadcast/", {}, format="json").status_code, 403
        )


# ===========================================================================
# 5. Notifications sent by earlier flows
# ===========================================================================

class NotificationHookTests(BaseTest):
    def test_supplier_approval_notifies_and_emails(self):
        user, profile = make_supplier("new@test.com", status=SupplierProfile.ApprovalStatus.PENDING, name="New")
        with self.captureOnCommitCallbacks(execute=True):
            response = self.admin.post(f"{API}/admin/suppliers/approve/", {"id": profile.id}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(Notification.objects.filter(user=user, kind="supplier.approve").exists())
        self.assertEqual(mail.outbox[-1].to, ["new@test.com"])

    @override_settings(NOTIFICATION_EMAILS=False)
    def test_emails_can_be_turned_off(self):
        user, profile = make_supplier("new@test.com", status=SupplierProfile.ApprovalStatus.PENDING, name="New")
        with self.captureOnCommitCallbacks(execute=True):
            self.admin.post(f"{API}/admin/suppliers/approve/", {"id": profile.id}, format="json")
        self.assertTrue(Notification.objects.filter(user=user).exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_listing_review_notifies_supplier(self):
        category = Category.objects.create(name="Photography")
        listing = Listing.objects.create(
            supplier=self.supplier_profile, category=category, title="Wedding Photos",
            price=Decimal("1000"), status=Listing.Status.PENDING_APPROVAL,
        )
        self.admin.post(f"{API}/admin/listings/reject/", {"id": listing.id, "reason": "Blurry photos"}, format="json")
        note = Notification.objects.get(user=self.supplier_user, kind="listing.rejected")
        self.assertIn("Blurry photos", note.body)

    def test_manual_activation_notifies_supplier(self):
        self.admin.post(
            f"{API}/admin/subscriptions/activate/",
            {"supplier_id": self.supplier_profile.id, "plan_id": self.plan.id, "note": "Cash"},
            format="json",
        )
        self.assertTrue(Notification.objects.filter(user=self.supplier_user, kind="subscription.activated").exists())

    def test_event_request_flow_notifications(self):
        activate_subscription(supplier=self.supplier_profile, plan=self.plan, source=SupplierSubscription.Source.MANUAL)
        category = Category.objects.create(name="Photography")
        event_type = EventType.objects.create(name="Marriage")
        city = City.objects.create(name="Pune", state=get_state())
        listing = Listing.objects.create(
            supplier=self.supplier_profile, category=category, title="Wedding Photos",
            price=Decimal("20000"), status=Listing.Status.APPROVED,
        )
        listing.cities.set([city])
        customer_user = make_user("customer@test.com")
        CustomerProfile.objects.create(user=customer_user, full_name="Asha")
        customer = client_for(customer_user)

        created = customer.post(
            f"{API}/customer/requests/create/",
            {"event_type_id": event_type.id, "city_id": city.id, "venue_pincode": "411045",
             "event_date": (timezone.localdate() + timedelta(days=30)).isoformat()},
            format="json",
        ).data
        item_id = customer.post(
            f"{API}/customer/requests/items/add/", {"request_id": created["id"], "category_id": category.id}, format="json"
        ).data["items"][0]["id"]
        customer.post(f"{API}/customer/requests/submit/", {"id": created["id"]}, format="json")
        self.assertTrue(Notification.objects.filter(user=self.admin_user, kind="request.submitted").exists())

        self.admin.post(
            f"{API}/admin/requests/send-to-suppliers/", {"item_id": item_id, "listing_ids": [listing.id]}, format="json"
        )
        self.assertTrue(Notification.objects.filter(user=self.supplier_user, kind="lead.new").exists())
        self.assertTrue(Notification.objects.filter(user=customer_user, kind="request.status").exists())

        lead = Lead.objects.get()
        self.supplier.post(f"{API}/supplier/leads/accept/", {"id": lead.id}, format="json")
        self.assertTrue(Notification.objects.filter(user=self.admin_user, kind="lead.answered").exists())

        self.admin.post(f"{API}/admin/requests/connect/", {"lead_id": lead.id}, format="json")
        self.assertTrue(Notification.objects.filter(user=customer_user, kind="request.connected").exists())
        self.assertTrue(Notification.objects.filter(user=self.supplier_user, kind="lead.connected").exists())


# ===========================================================================
# 6. Scheduled jobs and Celery without Redis
# ===========================================================================

class JobTests(BaseTest):
    def subscription_ending_in(self, hours):
        subscription = activate_subscription(
            supplier=self.supplier_profile, plan=self.plan, source=SupplierSubscription.Source.MANUAL
        )
        subscription.starts_at = timezone.now() - timedelta(days=30)
        subscription.expires_at = timezone.now() + timedelta(hours=hours)
        subscription.save()
        return subscription

    def run_reminders(self):
        out = StringIO()
        call_command("send_subscription_reminders", stdout=out)
        return out.getvalue()

    def test_reminders_are_sent_once_per_mark(self):
        subscription = self.subscription_ending_in(hours=60)  # 2.5 days -> the "3 days" reminder
        self.assertIn("Sent 1 reminder(s).", self.run_reminders())
        self.assertIn("Sent 0 reminder(s).", self.run_reminders())  # not twice
        self.assertEqual(
            set(SubscriptionReminder.objects.values_list("days_before", flat=True)), {3, 7}
        )  # 7 is skipped for good, it is too late for it

        subscription.expires_at = timezone.now() + timedelta(hours=12)
        subscription.save()
        self.assertIn("Sent 1 reminder(s).", self.run_reminders())  # the "1 day" reminder
        self.assertEqual(Notification.objects.filter(kind="subscription.reminder").count(), 2)

    def test_no_reminder_after_renewal(self):
        self.subscription_ending_in(hours=60)
        activate_subscription(supplier=self.supplier_profile, plan=self.plan, source=SupplierSubscription.Source.MANUAL)
        self.assertIn("Sent 0 reminder(s).", self.run_reminders())

    def test_expiry_tells_the_supplier(self):
        subscription = self.subscription_ending_in(hours=1)
        SupplierSubscription.objects.filter(pk=subscription.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        out = StringIO()
        call_command("expire_subscriptions", stdout=out)
        self.assertIn("1 subscription(s) marked EXPIRED.", out.getvalue())
        self.assertTrue(Notification.objects.filter(user=self.supplier_user, kind="subscription.expired").exists())

    def test_celery_runs_inline_without_redis(self):
        from event_requests.tasks import expire_leads_task
        from subscriptions.tasks import send_subscription_reminders_task

        self.assertTrue(settings.CELERY_TASK_ALWAYS_EAGER or settings.REDIS_URL)
        if not settings.REDIS_URL:
            self.assertEqual(expire_leads_task.delay().get(), 0)
            self.subscription_ending_in(hours=20)
            self.assertEqual(send_subscription_reminders_task.delay().get(), 1)

    def test_beat_schedule_lists_every_job(self):
        tasks = {job["task"] for job in settings.CELERY_BEAT_SCHEDULE.values()}
        self.assertEqual(tasks, {
            "event_requests.tasks.expire_leads_task",
            "subscriptions.tasks.expire_subscriptions_task",
            "subscriptions.tasks.send_subscription_reminders_task",
            "payments.tasks.expire_old_orders_task",
        })

    def test_push_is_off_without_firebase_file(self):
        from notifications.push import send_push

        DeviceToken.objects.create(user=self.supplier_user, token="abc", platform="ANDROID")
        note = Notification.objects.create(user=self.supplier_user, kind="test", title="Hi")
        self.assertEqual(send_push(note), 0)


# ===========================================================================
# Runner
# ===========================================================================

def run():
    import logging

    from django.test.runner import DiscoverRunner

    # Hide expected warnings (4xx/5xx answers, bad signatures) and task logs.
    for name in ("django.request", "payments", "celery", "kombu"):
        logging.getLogger(name).setLevel(logging.CRITICAL)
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
    print(f"BATCH 4 RESULT: {result.testsRun - failed}/{result.testsRun} passed")
    print("ALL TESTS PASSED" if failed == 0 else f"{failed} TEST(S) FAILED - paste this output back")
    print("=" * 60)
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    run()
