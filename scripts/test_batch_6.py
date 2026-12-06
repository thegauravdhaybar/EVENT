"""
Batch 6 tests:
  1. works without any worker: email / push sent straight away, retries,
     housekeeping, statuses brought up to date on read
  2. notifications: delete, admin push, broadcast push
  3. requests close by themselves after the event date (+ review request)
  4. reviews with the delivery check
  5. support tickets (customer, supplier, admin)
  6. admin: dashboard trends, reviews + support reports, reports list
  7. supplier dashboard
  8. URL rules for the new APIs

Run from the project folder (where manage.py is):

    python scripts/test_batch_6.py

To run every batch one after another:   python scripts/test_all.py
"""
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

from django.core import mail  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import TestCase, override_settings  # noqa: E402
from django.urls import URLPattern, URLResolver, get_resolver  # noqa: E402
from django.utils import timezone  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from accounts.models import CustomerProfile, SupplierProfile, User  # noqa: E402
from adminpanel.models import AuditLog  # noqa: E402
from common.permissions import IsAdmin, IsCustomer, IsSupplier  # noqa: E402
from config import housekeeping  # noqa: E402
from event_requests.models import Connection, EventRequest, Lead, RequestStatusHistory  # noqa: E402
from events.models import Category, EventType  # noqa: E402
from locations.models import City, State  # noqa: E402
from listings.models import Listing  # noqa: E402
from notifications.models import DeviceToken, Notification  # noqa: E402
from notifications.services import notify, notify_admins, retry_unsent  # noqa: E402
from payments.models import PaymentOrder  # noqa: E402
from subscriptions.models import SubscriptionPlan, SubscriptionReminder, SupplierSubscription  # noqa: E402
from subscriptions.services import activate_subscription  # noqa: E402
from support.models import Ticket  # noqa: E402

PASSWORD = "Str0ng!Passw0rd"
API = "/api/v1"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
Status = EventRequest.Status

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


def make_customer(email="customer@test.com"):
    user = make_user(email, phone="+919811111111", first_name="Priya", last_name="Shah")
    CustomerProfile.objects.create(user=user, full_name="Priya Shah")
    return user


def make_supplier(email="photo@test.com", name="Shree Photo", with_plan=True):
    user = make_user(email, role=User.Role.SUPPLIER, phone="+919822222222")
    profile = SupplierProfile.objects.create(
        user=user, business_name=name, approval_status=SupplierProfile.ApprovalStatus.APPROVED,
    )
    if with_plan:
        plan = SubscriptionPlan.objects.create(
            name=f"Plan {email}", duration_months=1, price=Decimal("499.00"), max_active_listings=5
        )
        activate_subscription(supplier=profile, plan=plan, source=SupplierSubscription.Source.MANUAL)
    return user, profile


def client_for(user):
    client = APIClient()
    response = client.post(f"{API}/auth/login/", {"email": user.email, "password": PASSWORD}, format="json")
    assert response.status_code == 200, response.data
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
    return client


def days_from_today(days):
    return timezone.localdate() + timedelta(days=days)


@override_settings(STORAGES=LOCAL_STORAGE, MEDIA_ROOT=TEST_MEDIA_ROOT)
class BaseTest(TestCase):
    def setUp(self):
        cache.clear()
        self.photography = Category.objects.create(name="Photography")
        self.catering = Category.objects.create(name="Catering")
        self.marriage = EventType.objects.create(name="Marriage")
        self.pune = City.objects.create(name="Pune", state=get_state())

        self.admin_user = make_admin()
        self.customer_user = make_customer()
        self.supplier_user, self.supplier = make_supplier()
        self.listing = Listing.objects.create(
            supplier=self.supplier, category=self.photography, title="Wedding Photos",
            price=Decimal("25000"), status=Listing.Status.APPROVED,
        )
        self.listing.cities.set([self.pune])

        self.admin = client_for(self.admin_user)
        self.customer = client_for(self.customer_user)
        self.supplier_client = client_for(self.supplier_user)
        # Logging in ran housekeeping once; start every test with a clean slate.
        cache.clear()

    def make_request(self, *, status=Status.CONFIRMED, event_days=-1, connected=True, customer=None):
        """A request (with one Photography item) created directly. Returns (request, connection or None)."""
        now = timezone.now()
        event_request = EventRequest.objects.create(
            customer=customer or self.customer_user, event_type=self.marriage, city=self.pune,
            event_date=days_from_today(event_days), status=status, submitted_at=now,
        )
        item = event_request.items.create(category=self.photography)
        lead = Lead.objects.create(
            request_item=item, supplier=self.supplier, listing=self.listing,
            status=Lead.Status.QUOTED if connected else Lead.Status.SENT,
            quoted_price=Decimal("22000"), expires_at=now + timedelta(hours=48),
        )
        connection = None
        if connected:
            connection = Connection.objects.create(
                request=event_request, request_item=item, supplier=self.supplier, lead=lead,
                agreed_price=Decimal("22000"), connected_by=self.admin_user,
            )
        return event_request, connection

    def completed_connection(self):
        """A request whose event was yesterday, closed by reading it. Returns the connection."""
        event_request, connection = self.make_request()
        self.customer.post(f"{API}/customer/requests/search/", {}, format="json")
        event_request.refresh_from_db()
        assert event_request.status == Status.COMPLETED
        return connection

    def review(self, connection, rating=5, delivered=True, comment="Lovely photos"):
        return self.customer.post(
            f"{API}/customer/reviews/create/",
            {"connection_id": connection.id, "rating": rating, "comment": comment, "delivered": delivered},
            format="json",
        )


# ===========================================================================
# 1. Works without any worker
# ===========================================================================

class NoWorkerTests(BaseTest):
    def test_email_is_sent_straight_away_without_celery(self):
        # Even if a Celery worker / Redis is broken, nothing is queued there any more.
        with mock.patch("notifications.tasks.deliver_notifications.delay", side_effect=RuntimeError("no broker")):
            with self.captureOnCommitCallbacks(execute=True):
                note = notify(self.customer_user, kind="test", title="Hello", body="Body")
        note.refresh_from_db()
        self.assertIsNotNone(note.email_sent_at)
        self.assertEqual(mail.outbox[-1].to, ["customer@test.com"])

    @override_settings(FCM_CREDENTIALS_FILE="/fake/firebase.json")
    def test_push_is_sent_straight_away(self):
        DeviceToken.objects.create(user=self.customer_user, token="tok-1", platform="ANDROID")
        with mock.patch("notifications.services.send_push", return_value=1) as send:
            with self.captureOnCommitCallbacks(execute=True):
                note = notify(self.customer_user, kind="test", title="Hi", email=False)
        send.assert_called_once()
        note.refresh_from_db()
        self.assertIsNotNone(note.push_sent_at)
        self.assertEqual(note.delivery_attempts, 1)

    @override_settings(FCM_CREDENTIALS_FILE="/fake/firebase.json")
    def test_failed_push_is_retried_up_to_three_times(self):
        with mock.patch("notifications.services.send_push", side_effect=RuntimeError("firebase down")):
            with self.captureOnCommitCallbacks(execute=True):
                note = notify(self.customer_user, kind="test", title="Hi", email=False)  # never raises
            self.assertEqual(retry_unsent(), 1)   # attempt 2
            self.assertEqual(retry_unsent(), 1)   # attempt 3
            self.assertEqual(retry_unsent(), 0)   # gives up
        note.refresh_from_db()
        self.assertIsNone(note.push_sent_at)
        self.assertEqual(note.delivery_attempts, 3)

        fresh = notify(self.customer_user, kind="test", title="Again", email=False)
        with mock.patch("notifications.services.send_push", return_value=1):
            self.assertEqual(retry_unsent(), 1)
        fresh.refresh_from_db()
        self.assertIsNotNone(fresh.push_sent_at)

    def test_failed_email_is_retried(self):
        with mock.patch("notifications.services.send_mail", side_effect=OSError("smtp down")):
            with self.captureOnCommitCallbacks(execute=True):
                note = notify(self.customer_user, kind="test", title="Hi")
        note.refresh_from_db()
        self.assertIsNone(note.email_sent_at)
        self.assertEqual(retry_unsent(), 1)
        note.refresh_from_db()
        self.assertIsNotNone(note.email_sent_at)

    @override_settings(HOUSEKEEPING_MINUTES=10)
    def test_housekeeping_runs_on_normal_traffic_at_most_once_per_interval(self):
        event_request, _ = self.make_request(status=Status.SUBMITTED, connected=False, event_days=5)
        lead = event_request.items.first().leads.first()
        Lead.objects.filter(pk=lead.pk).update(expires_at=timezone.now() - timedelta(hours=1))

        self.supplier_client.get(f"{API}/catalog/categories/")   # any request
        lead.refresh_from_db()
        self.assertEqual(lead.status, Lead.Status.EXPIRED)

        second = Lead.objects.create(
            request_item=lead.request_item, supplier=make_supplier("x@test.com", "X")[1],
            expires_at=timezone.now() - timedelta(hours=1),
        )
        self.supplier_client.get(f"{API}/catalog/categories/")   # inside the 10 minutes: no run
        second.refresh_from_db()
        self.assertEqual(second.status, Lead.Status.SENT)

    @override_settings(HOUSEKEEPING_MINUTES=0)
    def test_housekeeping_can_be_turned_off(self):
        with mock.patch("config.housekeeping.run_all") as run_all:
            self.supplier_client.get(f"{API}/catalog/categories/")
        run_all.assert_not_called()

    def test_one_failing_job_does_not_stop_the_others(self):
        with mock.patch("payments.services.expire_old_orders", side_effect=RuntimeError("boom")):
            results = housekeeping.run_all()
        self.assertEqual(results["expire_payment_orders"], "error")
        self.assertIn("close_past_requests", results)

    def test_run_housekeeping_command(self):
        out = StringIO()
        call_command("run_housekeeping", stdout=out)
        self.assertIn("Housekeeping done.", out.getvalue())
        self.assertIn("subscription_reminders", out.getvalue())

    def test_subscription_status_is_right_on_read(self):
        subscription = SupplierSubscription.objects.get(supplier=self.supplier)
        SupplierSubscription.objects.filter(pk=subscription.pk).update(
            starts_at=timezone.now() - timedelta(days=31), expires_at=timezone.now() - timedelta(minutes=1)
        )
        history = self.supplier_client.get(f"{API}/supplier/subscription/history/")
        self.assertEqual(history.data[0]["status"], "EXPIRED")
        self.supplier_client.get(f"{API}/supplier/subscription/")
        self.assertEqual(Notification.objects.filter(kind="subscription.expired").count(), 1)  # once

    def test_reminder_arrives_when_the_supplier_opens_the_app(self):
        SupplierSubscription.objects.filter(supplier=self.supplier).update(
            expires_at=timezone.now() + timedelta(hours=60)
        )
        self.supplier_client.get(f"{API}/supplier/notifications/unread-count/")
        self.assertTrue(Notification.objects.filter(user=self.supplier_user, kind="subscription.reminder").exists())
        self.assertTrue(SubscriptionReminder.objects.filter(days_before=3).exists())

    def test_reminder_is_not_sent_twice_by_two_runs(self):
        SupplierSubscription.objects.filter(supplier=self.supplier).update(
            expires_at=timezone.now() + timedelta(hours=60)
        )
        from subscriptions.services import send_renewal_reminders

        self.assertEqual(send_renewal_reminders(), 1)
        self.assertEqual(send_renewal_reminders(supplier=self.supplier), 0)

    def test_payment_orders_expire_on_read(self):
        plan = SubscriptionPlan.objects.first()
        order = PaymentOrder.objects.create(
            supplier=self.supplier, plan=plan, plan_name=plan.name, duration_months=1,
            amount=Decimal("499"), razorpay_order_id="order_OLD",
        )
        PaymentOrder.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(days=3))
        response = self.supplier_client.post(f"{API}/supplier/payments/search/", {}, format="json")
        self.assertEqual(response.data["results"][0]["status"], "EXPIRED")

    def test_leads_expire_on_read(self):
        event_request, _ = self.make_request(status=Status.SUPPLIERS_CONTACTED, connected=False, event_days=5)
        Lead.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
        response = self.supplier_client.post(f"{API}/supplier/leads/search/", {}, format="json")
        self.assertEqual(response.data["results"][0]["status"], "EXPIRED")


# ===========================================================================
# 2. Notifications
# ===========================================================================

class NotificationTests(BaseTest):
    def test_delete_some_and_all(self):
        first = notify(self.customer_user, kind="a", title="1")
        notify(self.customer_user, kind="a", title="2")
        other = notify(self.supplier_user, kind="a", title="not mine")

        response = self.customer.post(f"{API}/customer/notifications/delete/", {"ids": [first.id, other.id]},
                                      format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["deleted"], 1)
        self.assertTrue(Notification.objects.filter(pk=other.pk).exists())  # someone else's: untouched

        response = self.customer.post(f"{API}/customer/notifications/delete/", {"all": True}, format="json")
        self.assertEqual(response.data["deleted"], 1)
        self.assertEqual(response.data["unread_count"], 0)
        self.assertEqual(self.customer.post(f"{API}/customer/notifications/delete/", {}, format="json").status_code, 400)

    def test_delete_exists_for_every_role(self):
        notify(self.supplier_user, kind="a", title="1")
        self.assertEqual(
            self.supplier_client.post(f"{API}/supplier/notifications/delete/", {"all": True}, format="json").data["deleted"], 1
        )
        self.assertEqual(self.admin.post(f"{API}/admin/notifications/delete/", {"all": True}, format="json").status_code, 200)
        self.assertEqual(
            self.customer.post(f"{API}/supplier/notifications/delete/", {"all": True}, format="json").status_code, 403
        )

    def test_admins_also_get_push(self):
        notify_admins(kind="test", title="New thing")
        note = Notification.objects.get(user=self.admin_user, kind="test")
        self.assertTrue(note.push_wanted)
        self.assertFalse(note.email_wanted)

    @override_settings(FCM_CREDENTIALS_FILE="/fake/firebase.json")
    def test_broadcast_push_goes_out_in_one_go(self):
        with mock.patch("notifications.services.send_push_to_users", return_value=2) as send:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.admin.post(
                    f"{API}/admin/notifications/broadcast/",
                    {"audience": "ALL", "title": "Diwali offer", "body": "20% off plans"}, format="json",
                )
        self.assertEqual(response.status_code, 201, response.data)
        send.assert_called_once()
        self.assertFalse(Notification.objects.filter(kind="announcement", push_sent_at__isnull=True).exists())


# ===========================================================================
# 3. Requests close by themselves after the event date
# ===========================================================================

class AutoCloseTests(BaseTest):
    def test_connected_request_completes_the_day_after_the_event(self):
        event_request, _ = self.make_request(status=Status.CONFIRMED)
        response = self.customer.post(f"{API}/customer/requests/search/", {}, format="json")
        self.assertEqual(response.data["results"][0]["status"], "COMPLETED")
        event_request.refresh_from_db()
        self.assertIsNotNone(event_request.completed_at)
        history = RequestStatusHistory.objects.filter(request=event_request).last()
        self.assertIn("automatically", history.note)
        self.assertIsNone(history.changed_by)

        # Asked once to review, even if read again.
        self.customer.post(f"{API}/customer/requests/detail/", {"id": event_request.id}, format="json")
        self.assertEqual(Notification.objects.filter(user=self.customer_user, kind="review.request").count(), 1)

    def test_suppliers_contacted_with_a_connection_also_completes(self):
        event_request, _ = self.make_request(status=Status.SUPPLIERS_CONTACTED)
        self.admin.post(f"{API}/admin/requests/search/", {}, format="json")
        event_request.refresh_from_db()
        self.assertEqual(event_request.status, Status.COMPLETED)

    def test_request_without_a_supplier_is_cancelled(self):
        event_request, _ = self.make_request(status=Status.SUBMITTED, connected=False)
        self.admin.post(f"{API}/admin/requests/detail/", {"id": event_request.id}, format="json")
        event_request.refresh_from_db()
        self.assertEqual(event_request.status, Status.CANCELLED)
        self.assertEqual(event_request.cancel_reason, "Event date passed.")
        self.assertEqual(Lead.objects.get(request_item__request=event_request).status, Lead.Status.CANCELLED)
        self.assertFalse(Notification.objects.filter(kind="review.request").exists())

    def test_future_and_today_events_are_not_touched(self):
        future, _ = self.make_request(status=Status.CONFIRMED, event_days=3)
        today, _ = self.make_request(status=Status.CONFIRMED, event_days=0)
        self.customer.post(f"{API}/customer/requests/search/", {}, format="json")
        for event_request in (future, today):
            event_request.refresh_from_db()
            self.assertEqual(event_request.status, Status.CONFIRMED)

    def test_supplier_mark_done_is_optional(self):
        event_request, connection = self.make_request(status=Status.CONFIRMED)
        self.assertIsNone(connection.job_done_at)
        housekeeping.run_all()
        event_request.refresh_from_db()
        self.assertEqual(event_request.status, Status.COMPLETED)

    def test_admin_completing_by_hand_also_asks_for_a_review(self):
        event_request, _ = self.make_request(status=Status.CONFIRMED, event_days=5)
        response = self.admin.post(
            f"{API}/admin/requests/change-status/", {"id": event_request.id, "status": "COMPLETED"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(Notification.objects.filter(user=self.customer_user, kind="review.request").exists())


# ===========================================================================
# 4. Reviews with the delivery check
# ===========================================================================

class ReviewTests(BaseTest):
    def test_full_review_flow(self):
        connection = self.completed_connection()
        listed = self.customer.post(f"{API}/customer/reviews/search/", {}, format="json")
        self.assertEqual(listed.status_code, 200, listed.data)
        self.assertEqual(listed.data["to_review"][0]["connection_id"], connection.id)
        self.assertEqual(listed.data["to_review"][0]["business_name"], "Shree Photo")

        created = self.review(connection, rating=4)
        self.assertEqual(created.status_code, 201, created.data)
        self.assertIsNone(created.data["ticket_id"])
        self.assertTrue(Notification.objects.filter(user=self.supplier_user, kind="review.new").exists())

        listed = self.customer.post(f"{API}/customer/reviews/search/", {}, format="json")
        self.assertEqual(listed.data["to_review"], [])
        self.assertEqual(listed.data["results"][0]["rating"], 4)

        # Public: listing stars and the review list.
        card = APIClient().post(f"{API}/browse/listings/search/", {}, format="json").data["results"][0]
        self.assertEqual((card["rating_average"], card["rating_count"]), (4.0, 1))
        detail = APIClient().post(f"{API}/browse/listings/detail/", {"id": self.listing.id}, format="json").data
        self.assertEqual(detail["rating_count"], 1)
        public = APIClient().post(f"{API}/browse/reviews/search/", {"listing_id": self.listing.id}, format="json")
        self.assertEqual(public.status_code, 200, public.data)
        self.assertEqual(public.data["summary"]["average"], 4.0)
        self.assertEqual(public.data["results"][0]["customer_name"], "Priya S.")
        self.assertNotIn("delivered", public.data["results"][0])

    def test_not_delivered_opens_a_high_priority_ticket(self):
        connection = self.completed_connection()
        self.assertEqual(self.review(connection, rating=1, delivered=False, comment="").status_code, 400)  # needs why
        created = self.review(connection, rating=1, delivered=False, comment="Photographer never came")
        self.assertEqual(created.status_code, 201, created.data)
        ticket = Ticket.objects.get(pk=created.data["ticket_id"])
        self.assertEqual(ticket.category, Ticket.Category.DELIVERY)
        self.assertEqual(ticket.priority, Ticket.Priority.HIGH)
        self.assertEqual(ticket.request_id, connection.request_id)
        self.assertEqual(ticket.review_id, created.data["id"])
        self.assertTrue(Notification.objects.filter(user=self.admin_user, kind="ticket.new").exists())
        # The customer sees the ticket in their help screen too.
        tickets = self.customer.post(f"{API}/customer/support/tickets/search/", {}, format="json")
        self.assertEqual(tickets.data["results"][0]["id"], ticket.id)

    def test_review_rules(self):
        event_request, connection = self.make_request(status=Status.CONFIRMED, event_days=5)
        self.assertEqual(self.review(connection).status_code, 400)          # event not done yet

        connection = self.completed_connection()
        self.assertEqual(self.review(connection).status_code, 201)
        self.assertEqual(self.review(connection).status_code, 400)          # only once

        other = client_for(make_customer("other@test.com"))
        response = other.post(f"{API}/customer/reviews/create/",
                              {"connection_id": connection.id, "rating": 5, "delivered": True}, format="json")
        self.assertEqual(response.status_code, 400)                          # not your connection
        bad = self.customer.post(f"{API}/customer/reviews/create/",
                                 {"connection_id": connection.id, "rating": 6, "delivered": True}, format="json")
        self.assertEqual(bad.status_code, 400)

    @override_settings(REVIEW_WINDOW_DAYS=30)
    def test_review_window(self):
        connection = self.completed_connection()
        EventRequest.objects.filter(pk=connection.request_id).update(completed_at=timezone.now() - timedelta(days=31))
        self.assertEqual(self.review(connection).status_code, 400)
        listed = self.customer.post(f"{API}/customer/reviews/search/", {}, format="json")
        self.assertEqual(listed.data["to_review"], [])

    def test_supplier_sees_and_replies(self):
        connection = self.completed_connection()
        review_id = self.review(connection, rating=5).data["id"]
        mine = self.supplier_client.post(f"{API}/supplier/reviews/search/", {}, format="json")
        self.assertEqual(mine.data["summary"]["count"], 1)
        self.assertEqual(mine.data["summary"]["stars"]["5"], 1)

        reply = self.supplier_client.post(f"{API}/supplier/reviews/reply/", {"id": review_id, "reply": "Thank you!"},
                                          format="json")
        self.assertEqual(reply.status_code, 200, reply.data)
        self.assertEqual(reply.data["supplier_reply"], "Thank you!")

        other = client_for(make_supplier("other@test.com", "Other Co")[0])
        self.assertEqual(
            other.post(f"{API}/supplier/reviews/reply/", {"id": review_id, "reply": "x"}, format="json").status_code, 404
        )

    def test_admin_hides_a_review(self):
        connection = self.completed_connection()
        review_id = self.review(connection, rating=1, comment="rude words").data["id"]
        self.assertEqual(
            self.admin.post(f"{API}/admin/reviews/hide/", {"id": review_id, "hidden": True}, format="json").status_code, 400
        )
        hidden = self.admin.post(f"{API}/admin/reviews/hide/", {"id": review_id, "hidden": True, "reason": "Abusive"},
                                 format="json")
        self.assertEqual(hidden.status_code, 200, hidden.data)
        self.assertTrue(AuditLog.objects.filter(action="review.hide").exists())

        public = APIClient().post(f"{API}/browse/reviews/search/", {"supplier_id": self.supplier.id}, format="json")
        self.assertEqual(public.data["count"], 0)
        self.assertIsNone(public.data["summary"]["average"])

        found = self.admin.post(f"{API}/admin/reviews/search/", {"is_hidden": True}, format="json")
        self.assertEqual(found.data["count"], 1)
        self.assertEqual(found.data["results"][0]["hidden_reason"], "Abusive")

    def test_public_reviews_need_a_listing_or_supplier(self):
        self.assertEqual(APIClient().post(f"{API}/browse/reviews/search/", {}, format="json").status_code, 400)
        hidden_supplier = make_supplier("nolisting@test.com", "No Listing")[1]
        response = APIClient().post(f"{API}/browse/reviews/search/", {"supplier_id": hidden_supplier.id}, format="json")
        self.assertEqual(response.status_code, 404)


# ===========================================================================
# 5. Support tickets
# ===========================================================================

class SupportTests(BaseTest):
    def open(self, client=None, prefix="customer", **extra):
        body = {"subject": "Payment taken twice", "category": "PAYMENT", "message": "Please check", **extra}
        return (client or self.customer).post(f"{API}/{prefix}/support/tickets/create/", body, format="json")

    def test_customer_ticket_flow(self):
        created = self.open()
        self.assertEqual(created.status_code, 201, created.data)
        ticket_id = created.data["id"]
        self.assertEqual(created.data["status"], "OPEN")
        self.assertEqual(len(created.data["messages"]), 1)
        self.assertTrue(Notification.objects.filter(user=self.admin_user, kind="ticket.new").exists())

        reply = self.admin.post(f"{API}/admin/support/tickets/reply/", {"id": ticket_id, "message": "Refund sent"},
                                format="json")
        self.assertEqual(reply.status_code, 200, reply.data)
        self.assertEqual(reply.data["status"], "WAITING_FOR_USER")
        self.assertEqual(reply.data["assigned_to_id"], self.admin_user.id)
        self.assertIsNotNone(reply.data["first_staff_reply_at"])
        self.assertTrue(Notification.objects.filter(user=self.customer_user, kind="ticket.reply").exists())

        answer = self.customer.post(f"{API}/customer/support/tickets/reply/", {"id": ticket_id, "message": "Got it"},
                                    format="json")
        self.assertEqual(answer.data["status"], "OPEN")
        self.assertEqual([m["is_staff"] for m in answer.data["messages"]], [False, True, False])
        self.assertEqual(answer.data["messages"][1]["author_name"], "Support team")

        resolved = self.admin.post(f"{API}/admin/support/tickets/change-status/",
                                   {"id": ticket_id, "status": "RESOLVED", "note": "Done"}, format="json")
        self.assertEqual(resolved.data["status"], "RESOLVED")
        self.assertTrue(AuditLog.objects.filter(action="ticket.status").exists())

        closed = self.customer.post(f"{API}/customer/support/tickets/close/", {"id": ticket_id}, format="json")
        self.assertEqual(closed.data["status"], "CLOSED")
        again = self.customer.post(f"{API}/customer/support/tickets/reply/", {"id": ticket_id, "message": "x"},
                                   format="json")
        self.assertEqual(again.status_code, 409)

    def test_attachment_is_checked_and_stored(self):
        upload = SimpleUploadedFile("proof.png", PNG_BYTES, content_type="image/png")
        created = self.customer.post(
            f"{API}/customer/support/tickets/create/",
            {"subject": "Proof", "category": "OTHER", "message": "See file", "attachment": upload},
            format="multipart",
        )
        self.assertEqual(created.status_code, 201, created.data)
        message = created.data["messages"][0]
        self.assertTrue(message["attachment"].startswith("support/"))
        self.assertTrue(message["attachment_url"])
        self.assertEqual(message["attachment_type"], "image/png")

        fake = SimpleUploadedFile("virus.png", b"MZ not an image", content_type="image/png")
        response = self.customer.post(
            f"{API}/customer/support/tickets/create/",
            {"subject": "Bad", "category": "OTHER", "message": "x", "attachment": fake}, format="multipart",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Ticket.objects.count(), 1)  # nothing half-saved

    def test_request_link_must_be_mine(self):
        mine, _ = self.make_request(status=Status.CONFIRMED, event_days=5)
        self.assertEqual(self.open(request_id=mine.id).status_code, 201)
        other_customer = make_customer("other@test.com")
        theirs, _ = self.make_request(status=Status.CONFIRMED, event_days=5, customer=other_customer)
        self.assertEqual(self.open(request_id=theirs.id).status_code, 400)
        # A supplier may link a request they got a lead for.
        self.assertEqual(self.open(self.supplier_client, "supplier", request_id=theirs.id).status_code, 201)

    def test_users_only_see_their_own_tickets(self):
        supplier_ticket = self.open(self.supplier_client, "supplier").data["id"]
        self.assertEqual(
            self.customer.post(f"{API}/customer/support/tickets/detail/", {"id": supplier_ticket}, format="json").status_code,
            404,
        )
        self.assertEqual(self.customer.post(f"{API}/customer/support/tickets/search/", {}, format="json").data["count"], 0)
        self.assertEqual(
            self.customer.post(f"{API}/supplier/support/tickets/search/", {}, format="json").status_code, 403
        )

    def test_admin_search_assign_and_filters(self):
        first = self.open().data["id"]
        self.open(self.supplier_client, "supplier", subject="Listing not approved", category="LISTING")
        second_admin = make_admin("admin2@test.com")

        assigned = self.admin.post(f"{API}/admin/support/tickets/assign/",
                                   {"id": first, "admin_id": second_admin.id, "priority": "HIGH"}, format="json")
        self.assertEqual(assigned.status_code, 200, assigned.data)
        self.assertEqual(assigned.data["priority"], "HIGH")
        self.assertTrue(Notification.objects.filter(user=second_admin, kind="ticket.assigned").exists())

        def search(**body):
            return self.admin.post(f"{API}/admin/support/tickets/search/", body, format="json").data

        self.assertEqual(search()["count"], 2)
        self.assertEqual(search(status="OPEN_ANY")["count"], 2)
        self.assertEqual(search(unassigned=True)["count"], 1)
        self.assertEqual(search(role="SUPPLIER")["results"][0]["category"], "LISTING")
        self.assertEqual(search(search=f"#{first}")["results"][0]["id"], first)
        self.assertEqual(search(priority="HIGH")["count"], 1)
        detail = self.admin.post(f"{API}/admin/support/tickets/detail/", {"id": first}, format="json")
        self.assertEqual(detail.data["user_email"], "customer@test.com")

    @override_settings(SUPPORT_AUTO_CLOSE_DAYS=7)
    def test_resolved_tickets_close_by_themselves(self):
        ticket_id = self.open().data["id"]
        old = timezone.now() - timedelta(days=8)
        Ticket.objects.filter(pk=ticket_id).update(status="RESOLVED", resolved_at=old, last_message_at=old)
        listed = self.customer.post(f"{API}/customer/support/tickets/search/", {}, format="json")
        self.assertEqual(listed.data["results"][0]["status"], "CLOSED")


# ===========================================================================
# 6. Admin: dashboard, reports, reports list
# ===========================================================================

class AdminReportTests(BaseTest):
    def test_dashboard_has_trends_tickets_and_reviews(self):
        self.completed_connection()
        Ticket.objects.create(user=self.customer_user, role="CUSTOMER", subject="Help", priority="HIGH")
        data = self.admin.get(f"{API}/admin/dashboard/").data
        self.assertEqual(len(data["trends"]), 12)
        self.assertEqual(data["trends"][-1]["month"], timezone.localdate().strftime("%Y-%m"))
        self.assertGreaterEqual(data["trends"][-1]["connections"], 1)
        self.assertEqual(data["to_do"]["tickets_to_answer"], 1)
        self.assertEqual(data["support"]["high_priority"], 1)
        self.assertIn("average_rating", data["reviews"])
        self.assertIn("revenue", data)  # batch 5 parts still there

    def test_reviews_report(self):
        connection = self.completed_connection()
        self.review(connection, rating=2, delivered=False, comment="Half the photos missing")
        today = timezone.localdate().isoformat()
        data = self.admin.post(f"{API}/admin/reports/reviews/", {"date_from": today, "date_to": today},
                               format="json").data
        self.assertEqual(data["summary"]["count"], 1)
        self.assertEqual(data["summary"]["not_delivered"], 1)
        self.assertEqual(data["summary"]["average_rating"], 2.0)
        self.assertIn("previous_period", data["summary"])
        self.assertEqual(data["lowest_rated"][0]["business_name"], "Shree Photo")
        self.assertEqual(data["not_delivered"][0]["tickets"][0]["status"], "OPEN")
        self.assertEqual(len(data["by_month"]), 12)

    def test_support_report(self):
        Ticket.objects.create(user=self.customer_user, role="CUSTOMER", subject="A", category="PAYMENT")
        ticket = Ticket.objects.create(user=self.supplier_user, role="SUPPLIER", subject="B", category="LISTING")
        self.admin.post(f"{API}/admin/support/tickets/reply/", {"id": ticket.id, "message": "On it"}, format="json")
        data = self.admin.post(f"{API}/admin/reports/support/", {}, format="json").data
        self.assertEqual(data["summary"]["total"], 2)
        self.assertEqual(data["by_role"], {"CUSTOMER": 1, "SUPPLIER": 1})
        self.assertEqual(data["by_category"]["PAYMENT"], 1)
        self.assertIsNotNone(data["summary"]["avg_first_reply_hours"])
        self.assertEqual(data["open_by_admin"][0]["admin_id"], self.admin_user.id)

    def test_reports_list(self):
        data = self.admin.get(f"{API}/admin/reports/list/").data["results"]
        self.assertEqual([row["key"] for row in data], ["revenue", "requests", "suppliers", "reviews", "support"])
        urls = {url for url, _, _ in all_api_views()}
        for row in data:
            self.assertIn(row["url"].lstrip("/"), urls)

    def test_new_reports_are_admin_only(self):
        for url in ("admin/reports/reviews/", "admin/reports/support/"):
            self.assertEqual(self.supplier_client.post(f"{API}/{url}", {}, format="json").status_code, 403)
        self.assertEqual(self.customer.get(f"{API}/admin/reports/list/").status_code, 403)


# ===========================================================================
# 7. Supplier dashboard
# ===========================================================================

class SupplierDashboardTests(BaseTest):
    def test_dashboard(self):
        self.make_request(status=Status.CONFIRMED, event_days=10)        # upcoming job
        self.make_request(status=Status.SUBMITTED, connected=False, event_days=20)  # new lead
        data = self.supplier_client.get(f"{API}/supplier/dashboard/").data
        self.assertTrue(data["subscription"]["has_active_plan"])
        self.assertEqual(data["cards"]["new_leads"], 1)
        self.assertEqual(data["cards"]["upcoming_jobs"], 1)
        self.assertEqual(data["cards"]["leads_this_month"], 2)
        self.assertEqual(data["cards"]["live_listings"], 1)
        self.assertEqual(data["upcoming_events"][0]["service"], "Photography")
        self.assertEqual(len(data["trends"]), 6)
        self.assertEqual(data["by_listing"][0]["leads"], 2)
        self.assertEqual(data["by_listing"][0]["connections"], 1)

    def test_completed_jobs_and_rating(self):
        connection = self.completed_connection()
        self.review(connection, rating=5)
        data = self.supplier_client.get(f"{API}/supplier/dashboard/").data
        self.assertEqual(data["cards"]["completed_jobs"], 1)
        self.assertEqual(data["cards"]["rating_average"], 5.0)

    def test_supplier_only(self):
        self.assertEqual(self.customer.get(f"{API}/supplier/dashboard/").status_code, 403)
        self.assertEqual(self.admin.get(f"{API}/supplier/dashboard/").status_code, 403)


# ===========================================================================
# 8. URL rules for the new APIs
# ===========================================================================

def all_api_views():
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


NEW_URLS = [
    "admin/reports/list/", "admin/reports/reviews/", "admin/reports/support/",
    "supplier/dashboard/",
    "customer/notifications/delete/", "supplier/notifications/delete/", "admin/notifications/delete/",
    "customer/reviews/create/", "customer/reviews/search/", "supplier/reviews/search/",
    "supplier/reviews/reply/", "admin/reviews/search/", "admin/reviews/hide/", "browse/reviews/search/",
    *[f"{role}/support/tickets/{action}/" for role in ("customer", "supplier")
      for action in ("create", "search", "detail", "reply", "close")],
    *[f"admin/support/tickets/{action}/" for action in ("search", "detail", "reply", "assign", "change-status")],
]


class UrlRuleTests(TestCase):
    def test_all_29_new_urls_exist_with_the_right_role(self):
        self.assertEqual(len(NEW_URLS), 29)
        views = {url: (view_class, initkwargs) for url, view_class, initkwargs in all_api_views()}
        expected = {"admin/": IsAdmin, "supplier/": IsSupplier, "customer/": IsCustomer}
        for url in NEW_URLS:
            full = f"api/v1/{url}"
            self.assertIn(full, views, url)
            self.assertNotIn("<", full)
            view_class, initkwargs = views[full]
            permissions = initkwargs.get("permission_classes") or view_class.permission_classes
            for prefix, permission in expected.items():
                if url.startswith(prefix):
                    self.assertIn(permission, permissions, url)


# ===========================================================================
# Runner
# ===========================================================================

def run():
    import logging

    from django.test.runner import DiscoverRunner

    for name in ("django.request", "payments", "celery", "kombu", "notifications", "config.housekeeping"):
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
    print(f"BATCH 6 RESULT: {result.testsRun - failed}/{result.testsRun} passed")
    print("ALL TESTS PASSED" if failed == 0 else f"{failed} TEST(S) FAILED - paste this output back")
    print("=" * 60)
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    run()
