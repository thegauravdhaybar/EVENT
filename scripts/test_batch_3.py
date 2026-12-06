"""
Batch 3 tests: customer event requests (package of services), admin request
inbox, supplier matching, leads (accept / decline / quote / expire), connect,
confirm and job done.

Run from the project folder (where manage.py is):

    python scripts/test_batch_3.py

It creates a separate MySQL test database (test_<DB_NAME>), runs every test,
deletes the test database and prints a summary. Your real data is not touched.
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

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.core.cache import cache  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import TestCase, override_settings  # noqa: E402
from django.utils import timezone  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from accounts.models import CustomerProfile, SupplierProfile, User  # noqa: E402
from adminpanel.models import AuditLog  # noqa: E402
from event_requests.models import Connection, EventRequest, Lead, RequestNote  # noqa: E402
from events.models import Category, EventType  # noqa: E402
from locations.models import City, State  # noqa: E402
from listings.models import Listing  # noqa: E402
from subscriptions.models import SubscriptionPlan, SupplierSubscription  # noqa: E402
from subscriptions.services import activate_subscription, cancel_subscription  # noqa: E402

PASSWORD = "Str0ng!Passw0rd"
API = "/api/v1"

TEST_MEDIA_ROOT = tempfile.mkdtemp(prefix="event_test_media_")
LOCAL_STORAGE = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": TEST_MEDIA_ROOT, "base_url": "/media/", "allow_overwrite": True},
    },
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

Status = EventRequest.Status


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


def make_customer(email="customer@test.com", name="Asha Patil"):
    user = make_user(email, phone="+919811111111")
    CustomerProfile.objects.create(user=user, full_name=name)
    return user


def make_supplier(email, name, with_plan=True):
    user = make_user(email, role=User.Role.SUPPLIER, phone="+919822222222")
    profile = SupplierProfile.objects.create(
        user=user, business_name=name, 
        approval_status=SupplierProfile.ApprovalStatus.APPROVED,
    )
    if with_plan:
        plan = SubscriptionPlan.objects.create(
            name=f"Plan {email}", duration_months=1, price=Decimal("499.00"), max_active_listings=5
        )
        activate_subscription(supplier=profile, plan=plan, source=SupplierSubscription.Source.MANUAL)
    return user, profile


def make_listing(profile, category, cities, price="20000.00", title="Service"):
    """A live (approved) listing, created directly to keep these tests short."""
    listing = Listing.objects.create(
        supplier=profile, category=category, title=title, price=Decimal(price),
        status=Listing.Status.APPROVED,
    )
    listing.cities.set(cities)
    return listing


def client_for(user):
    client = APIClient()
    response = client.post(f"{API}/auth/login/", {"email": user.email, "password": PASSWORD}, format="json")
    assert response.status_code == 200, response.data
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
    return client


def future(days=30):
    return (timezone.localdate() + timedelta(days=days)).isoformat()


@override_settings(STORAGES=LOCAL_STORAGE, MEDIA_ROOT=TEST_MEDIA_ROOT)
class BaseTest(TestCase):
    def setUp(self):
        cache.clear()
        self.photography = Category.objects.create(name="Photography")
        self.catering = Category.objects.create(name="Catering")
        self.marriage = EventType.objects.create(name="Marriage")
        self.pune = City.objects.create(name="Pune", state=get_state())
        self.mumbai = City.objects.create(name="Mumbai", state=get_state())

        self.admin_user = make_admin()
        self.admin = client_for(self.admin_user)
        self.customer_user = make_customer()
        self.customer = client_for(self.customer_user)

        self.photo_user, self.photo_supplier = make_supplier("photo@test.com", "Shree Photo")
        self.photo_listing = make_listing(
            self.photo_supplier, self.photography, [self.pune], price="25000.00", title="Wedding Photos"
        )
        self.photographer = client_for(self.photo_user)

    # ----- customer helpers -----

    def create_request(self, **overrides):
        body = {
            "event_type_id": self.marriage.id,
            "event_date": future(),
            "city_id": self.pune.id,
            "venue": "Lawns, Baner",
            "venue_pincode": "411045",
            "guest_count": 300,
            "budget": "200000.00",
        }
        body.update(overrides)
        response = self.customer.post(f"{API}/customer/requests/create/", body, format="json")
        assert response.status_code == 201, response.data
        return response.data

    def add_item(self, request_id, category=None, **extra):
        body = {"request_id": request_id, "category_id": (category or self.photography).id, **extra}
        return self.customer.post(f"{API}/customer/requests/items/add/", body, format="json")

    def submitted_request(self):
        """A SUBMITTED request with one Photography item. Returns (request_id, item_id)."""
        created = self.create_request()
        added = self.add_item(created["id"])
        assert added.status_code == 201, added.data
        submit = self.customer.post(f"{API}/customer/requests/submit/", {"id": created["id"]}, format="json")
        assert submit.status_code == 200, submit.data
        return created["id"], added.data["items"][0]["id"]

    def send_lead(self, item_id, listing=None):
        listing = listing or self.photo_listing
        response = self.admin.post(
            f"{API}/admin/requests/send-to-suppliers/",
            {"item_id": item_id, "listing_ids": [listing.id], "message": "Please quote"},
            format="json",
        )
        assert response.status_code == 201, response.data
        return response.data["created_lead_ids"][0]

    def connected_request(self):
        """Submitted, lead sent, supplier quoted, admin connected. Returns (request_id, lead_id)."""
        request_id, item_id = self.submitted_request()
        lead_id = self.send_lead(item_id)
        quote = self.photographer.post(
            f"{API}/supplier/leads/quote/", {"id": lead_id, "quoted_price": "22000.00"}, format="json"
        )
        assert quote.status_code == 200, quote.data
        connect = self.admin.post(f"{API}/admin/requests/connect/", {"lead_id": lead_id}, format="json")
        assert connect.status_code == 201, connect.data
        return request_id, lead_id


# ===========================================================================
# 1. Customer: build a request
# ===========================================================================

class CustomerRequestTests(BaseTest):
    def test_create_request_starts_as_draft(self):
        data = self.create_request()
        self.assertEqual(data["status"], Status.DRAFT)
        self.assertEqual(data["city"]["name"], "Pune")
        self.assertEqual(data["items"], [])
        self.assertEqual(data["estimated_total"], "0")

    def test_event_date_must_be_in_future(self):
        response = self.customer.post(
            f"{API}/customer/requests/create/",
            {"event_type_id": self.marriage.id, "event_date": timezone.localdate().isoformat(), "city_id": self.pune.id},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("event_date", response.data["errors"])

    def test_inactive_city_is_refused(self):
        self.mumbai.is_active = False
        self.mumbai.save()
        response = self.customer.post(
            f"{API}/customer/requests/create/",
            {"event_type_id": self.marriage.id, "event_date": future(), "city_id": self.mumbai.id},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("city_id", response.data["errors"])

    def test_add_items_and_estimated_total(self):
        request_id = self.create_request()["id"]
        with_listing = self.add_item(request_id, preferred_listing_id=self.photo_listing.id, quantity=2)
        self.assertEqual(with_listing.status_code, 201, with_listing.data)
        without_listing = self.add_item(request_id, category=self.catering, notes="Veg only")
        self.assertEqual(without_listing.status_code, 201, without_listing.data)

        data = without_listing.data
        self.assertEqual(data["item_count"], 2)
        self.assertEqual(data["estimated_total"], "50000.00")  # 25000 x 2, catering has no listing

    def test_preferred_listing_must_match_category(self):
        request_id = self.create_request()["id"]
        response = self.add_item(request_id, category=self.catering, preferred_listing_id=self.photo_listing.id)
        self.assertEqual(response.status_code, 400)
        self.assertIn("preferred_listing_id", response.data["errors"])

    def test_hidden_listing_cannot_be_preferred(self):
        self.photo_listing.status = Listing.Status.PAUSED
        self.photo_listing.save()
        request_id = self.create_request()["id"]
        response = self.add_item(request_id, preferred_listing_id=self.photo_listing.id)
        self.assertEqual(response.status_code, 400)

    def test_update_and_remove_item(self):
        request_id = self.create_request()["id"]
        item_id = self.add_item(request_id).data["items"][0]["id"]

        updated = self.customer.post(
            f"{API}/customer/requests/items/update/", {"id": item_id, "quantity": 3, "notes": "Drone too"}, format="json"
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.data["items"][0]["quantity"], 3)

        removed = self.customer.post(f"{API}/customer/requests/items/remove/", {"id": item_id}, format="json")
        self.assertEqual(removed.status_code, 200, removed.data)
        self.assertEqual(removed.data["items"], [])

    def test_update_draft_request(self):
        request_id = self.create_request()["id"]
        response = self.customer.post(
            f"{API}/customer/requests/update/", {"id": request_id, "guest_count": 450, "venue": "Hall"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["guest_count"], 450)
        self.assertEqual(response.data["venue"], "Hall")

    def test_submit_needs_at_least_one_item(self):
        request_id = self.create_request()["id"]
        response = self.customer.post(f"{API}/customer/requests/submit/", {"id": request_id}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_submit_locks_the_request(self):
        request_id, item_id = self.submitted_request()
        event_request = EventRequest.objects.get(pk=request_id)
        self.assertEqual(event_request.status, Status.SUBMITTED)
        self.assertIsNotNone(event_request.submitted_at)

        update = self.customer.post(f"{API}/customer/requests/update/", {"id": request_id, "guest_count": 5}, format="json")
        self.assertEqual(update.status_code, 400)
        add = self.add_item(request_id, category=self.catering)
        self.assertEqual(add.status_code, 400)
        delete = self.customer.post(f"{API}/customer/requests/delete/", {"id": request_id}, format="json")
        self.assertEqual(delete.status_code, 400)

    def test_delete_draft(self):
        request_id = self.create_request()["id"]
        response = self.customer.post(f"{API}/customer/requests/delete/", {"id": request_id}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(EventRequest.objects.filter(pk=request_id).exists())

    def test_search_my_requests_and_timeline(self):
        self.create_request()
        request_id, _ = self.submitted_request()

        everything = self.customer.post(f"{API}/customer/requests/search/", {}, format="json")
        self.assertEqual(everything.data["count"], 2)
        submitted = self.customer.post(f"{API}/customer/requests/search/", {"status": "SUBMITTED"}, format="json")
        self.assertEqual(submitted.data["count"], 1)

        timeline = self.customer.post(f"{API}/customer/requests/timeline/", {"id": request_id}, format="json")
        self.assertEqual(timeline.status_code, 200)
        self.assertEqual(timeline.data[-1]["to_status"], Status.SUBMITTED)

    def test_customer_cannot_see_other_customers_request(self):
        request_id = self.create_request()["id"]
        other = client_for(make_customer("other@test.com"))
        response = other.post(f"{API}/customer/requests/detail/", {"id": request_id}, format="json")
        self.assertEqual(response.status_code, 404)

    def test_customer_cancels_with_reason(self):
        request_id, item_id = self.submitted_request()
        lead_id = self.send_lead(item_id)
        response = self.customer.post(
            f"{API}/customer/requests/cancel/", {"id": request_id, "reason": "Event postponed"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], Status.CANCELLED)
        self.assertEqual(response.data["cancel_reason"], "Event postponed")
        # Open leads are cancelled too, so suppliers stop working on it.
        self.assertEqual(Lead.objects.get(pk=lead_id).status, Lead.Status.CANCELLED)

    def test_role_separation(self):
        # Batch 10: a supplier is also a customer and may use the customer APIs.
        supplier_try = self.photographer.post(f"{API}/customer/requests/search/", {}, format="json")
        self.assertEqual(supplier_try.status_code, 200)
        self.assertEqual(supplier_try.data["count"], 0)  # never sees other customers' requests
        customer_try = self.customer.post(f"{API}/admin/requests/search/", {}, format="json")
        self.assertEqual(customer_try.status_code, 403)
        customer_leads = self.customer.post(f"{API}/supplier/leads/search/", {}, format="json")
        self.assertEqual(customer_leads.status_code, 403)
        anonymous = APIClient().post(f"{API}/customer/requests/search/", {}, format="json")
        self.assertEqual(anonymous.status_code, 401)


# ===========================================================================
# 2. Admin: inbox and request work
# ===========================================================================

class AdminInboxTests(BaseTest):
    def test_inbox_hides_drafts_and_filters(self):
        self.create_request()  # draft, not shown
        request_id, _ = self.submitted_request()

        inbox = self.admin.post(f"{API}/admin/requests/search/", {}, format="json")
        self.assertEqual(inbox.status_code, 200)
        self.assertEqual(inbox.data["count"], 1)
        self.assertEqual(inbox.data["results"][0]["id"], request_id)
        self.assertEqual(inbox.data["results"][0]["customer_email"], "customer@test.com")

        by_city = self.admin.post(f"{API}/admin/requests/search/", {"city_id": self.mumbai.id}, format="json")
        self.assertEqual(by_city.data["count"], 0)
        by_name = self.admin.post(f"{API}/admin/requests/search/", {"search": "asha"}, format="json")
        self.assertEqual(by_name.data["count"], 1)
        by_number = self.admin.post(f"{API}/admin/requests/search/", {"search": f"#{request_id}"}, format="json")
        self.assertEqual(by_number.data["count"], 1)

    def test_counts(self):
        self.create_request()
        self.submitted_request()
        response = self.admin.get(f"{API}/admin/requests/counts/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data[Status.SUBMITTED], 1)
        self.assertNotIn(Status.DRAFT, response.data)

    def test_detail_shows_customer_contact(self):
        request_id, _ = self.submitted_request()
        response = self.admin.post(f"{API}/admin/requests/detail/", {"id": request_id}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["customer"]["full_name"], "Asha Patil")
        self.assertEqual(response.data["customer"]["phone"], "+919811111111")

    def test_assign_and_unassign(self):
        request_id, _ = self.submitted_request()
        assigned = self.admin.post(
            f"{API}/admin/requests/assign/", {"id": request_id, "admin_id": self.admin_user.id}, format="json"
        )
        self.assertEqual(assigned.status_code, 200, assigned.data)
        self.assertEqual(assigned.data["assigned_to_email"], "admin@test.com")
        self.assertTrue(AuditLog.objects.filter(action="request.assign").exists())

        mine = self.admin.post(f"{API}/admin/requests/search/", {"assigned_to_id": self.admin_user.id}, format="json")
        self.assertEqual(mine.data["count"], 1)

        unassigned = self.admin.post(f"{API}/admin/requests/assign/", {"id": request_id, "admin_id": None}, format="json")
        self.assertIsNone(unassigned.data["assigned_to_email"])

    def test_cannot_assign_to_non_admin(self):
        request_id, _ = self.submitted_request()
        response = self.admin.post(
            f"{API}/admin/requests/assign/", {"id": request_id, "admin_id": self.customer_user.id}, format="json"
        )
        self.assertEqual(response.status_code, 404)

    def test_internal_note_is_hidden_from_customer(self):
        request_id, _ = self.submitted_request()
        response = self.admin.post(
            f"{API}/admin/requests/notes/add/", {"id": request_id, "text": "Called customer"}, format="json"
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["admin_notes"][0]["text"], "Called customer")
        self.assertEqual(RequestNote.objects.count(), 1)

        customer_view = self.customer.post(f"{API}/customer/requests/detail/", {"id": request_id}, format="json")
        self.assertNotIn("admin_notes", customer_view.data)

    def test_status_moves_follow_the_rules(self):
        request_id, _ = self.submitted_request()
        review = self.admin.post(
            f"{API}/admin/requests/change-status/", {"id": request_id, "status": "UNDER_REVIEW"}, format="json"
        )
        self.assertEqual(review.status_code, 200, review.data)
        jump = self.admin.post(
            f"{API}/admin/requests/change-status/", {"id": request_id, "status": "COMPLETED"}, format="json"
        )
        self.assertEqual(jump.status_code, 400)
        self.assertTrue(AuditLog.objects.filter(action="request.status").exists())

    def test_admin_cancel_needs_a_note(self):
        request_id, _ = self.submitted_request()
        no_note = self.admin.post(
            f"{API}/admin/requests/change-status/", {"id": request_id, "status": "CANCELLED"}, format="json"
        )
        self.assertEqual(no_note.status_code, 400)
        with_note = self.admin.post(
            f"{API}/admin/requests/change-status/",
            {"id": request_id, "status": "CANCELLED", "note": "Customer unreachable"},
            format="json",
        )
        self.assertEqual(with_note.status_code, 200)
        self.assertEqual(with_note.data["status"], Status.CANCELLED)

    def test_admin_cannot_touch_a_draft(self):
        request_id = self.create_request()["id"]
        response = self.admin.post(
            f"{API}/admin/requests/change-status/", {"id": request_id, "status": "UNDER_REVIEW"}, format="json"
        )
        self.assertEqual(response.status_code, 409)

    def test_reschedule_writes_timeline(self):
        request_id, _ = self.submitted_request()
        new_date = future(60)
        response = self.admin.post(
            f"{API}/admin/requests/update/",
            {"id": request_id, "event_date": new_date, "note": "Moved by customer call"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["event_date"], new_date)
        self.assertEqual(response.data["history"][-1]["note"], "Moved by customer call")
        self.assertTrue(AuditLog.objects.filter(action="request.update").exists())

        past = self.admin.post(
            f"{API}/admin/requests/update/",
            {"id": request_id, "event_date": "2020-01-01", "note": "oops"},
            format="json",
        )
        self.assertEqual(past.status_code, 400)


# ===========================================================================
# 3. Matching and sending leads
# ===========================================================================

class MatchingTests(BaseTest):
    def test_suggestions_match_category_city_and_plan(self):
        # Fits: cheaper photographer in Pune.
        cheap_user, cheap = make_supplier("cheap@test.com", "Budget Clicks")
        cheap_listing = make_listing(cheap, self.photography, [self.pune], price="15000.00")
        # Does not fit: wrong city, wrong category, no running plan.
        _, mumbai_only = make_supplier("mumbai@test.com", "Mumbai Photo")
        make_listing(mumbai_only, self.photography, [self.mumbai])
        _, caterer = make_supplier("food@test.com", "Tasty Caterers")
        make_listing(caterer, self.catering, [self.pune])
        _, no_plan = make_supplier("noplan@test.com", "No Plan Photo", with_plan=False)
        make_listing(no_plan, self.photography, [self.pune])

        _, item_id = self.submitted_request()
        response = self.admin.post(f"{API}/admin/requests/suggest-suppliers/", {"item_id": item_id}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [row["listing_id"] for row in response.data], [cheap_listing.id, self.photo_listing.id]
        )  # cheapest first
        self.assertTrue(all(row["within_budget"] for row in response.data))
        self.assertFalse(any(row["already_sent"] for row in response.data))

    def test_send_leads_moves_request_and_skips_duplicates(self):
        request_id, item_id = self.submitted_request()
        first = self.admin.post(
            f"{API}/admin/requests/send-to-suppliers/",
            {"item_id": item_id, "listing_ids": [self.photo_listing.id]},
            format="json",
        )
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(len(first.data["created_lead_ids"]), 1)
        self.assertEqual(first.data["status"], Status.SUPPLIERS_CONTACTED)
        self.assertIsNotNone(first.data["first_response_at"])
        self.assertTrue(AuditLog.objects.filter(action="request.send_leads").exists())

        again = self.admin.post(
            f"{API}/admin/requests/send-to-suppliers/",
            {"item_id": item_id, "listing_ids": [self.photo_listing.id]},
            format="json",
        )
        self.assertEqual(again.status_code, 201)
        self.assertEqual(again.data["created_lead_ids"], [])
        self.assertEqual(again.data["skipped_listing_ids"], [self.photo_listing.id])
        self.assertEqual(Lead.objects.count(), 1)

        suggestions = self.admin.post(f"{API}/admin/requests/suggest-suppliers/", {"item_id": item_id}, format="json")
        self.assertTrue(suggestions.data[0]["already_sent"])

    def test_cannot_send_unmatched_listing(self):
        _, item_id = self.submitted_request()
        _, mumbai_only = make_supplier("mumbai@test.com", "Mumbai Photo")
        wrong_city = make_listing(mumbai_only, self.photography, [self.mumbai])
        response = self.admin.post(
            f"{API}/admin/requests/send-to-suppliers/",
            {"item_id": item_id, "listing_ids": [wrong_city.id]},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("listing_ids", response.data["errors"])

    def test_cannot_send_leads_for_draft(self):
        request_id = self.create_request()["id"]
        item_id = self.add_item(request_id).data["items"][0]["id"]
        response = self.admin.post(
            f"{API}/admin/requests/send-to-suppliers/",
            {"item_id": item_id, "listing_ids": [self.photo_listing.id]},
            format="json",
        )
        self.assertEqual(response.status_code, 400)


# ===========================================================================
# 4. Supplier: leads
# ===========================================================================

class SupplierLeadTests(BaseTest):
    def test_supplier_sees_lead_without_customer_contact(self):
        _, item_id = self.submitted_request()
        lead_id = self.send_lead(item_id)

        inbox = self.photographer.post(f"{API}/supplier/leads/search/", {}, format="json")
        self.assertEqual(inbox.status_code, 200)
        self.assertEqual(inbox.data["count"], 1)
        self.assertEqual(inbox.data["results"][0]["status"], Lead.Status.SENT)

        detail = self.photographer.post(f"{API}/supplier/leads/detail/", {"id": lead_id}, format="json")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["status"], Lead.Status.VIEWED)
        self.assertEqual(detail.data["admin_message"], "Please quote")
        self.assertIsNone(detail.data["connection"])
        self.assertNotIn("customer@test.com", str(detail.data))

    def test_other_supplier_cannot_open_lead(self):
        _, item_id = self.submitted_request()
        lead_id = self.send_lead(item_id)
        other_user, _ = make_supplier("other@test.com", "Other Photo")
        response = client_for(other_user).post(f"{API}/supplier/leads/detail/", {"id": lead_id}, format="json")
        self.assertEqual(response.status_code, 404)

    def test_accept(self):
        _, item_id = self.submitted_request()
        lead_id = self.send_lead(item_id)
        response = self.photographer.post(
            f"{API}/supplier/leads/accept/", {"id": lead_id, "message": "Available"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], Lead.Status.ACCEPTED)
        self.assertEqual(response.data["supplier_message"], "Available")

    def test_decline_needs_reason_and_ends_the_lead(self):
        _, item_id = self.submitted_request()
        lead_id = self.send_lead(item_id)
        no_reason = self.photographer.post(f"{API}/supplier/leads/decline/", {"id": lead_id}, format="json")
        self.assertEqual(no_reason.status_code, 400)

        declined = self.photographer.post(
            f"{API}/supplier/leads/decline/", {"id": lead_id, "reason": "Booked that day"}, format="json"
        )
        self.assertEqual(declined.data["status"], Lead.Status.DECLINED)
        accept_later = self.photographer.post(f"{API}/supplier/leads/accept/", {"id": lead_id}, format="json")
        self.assertEqual(accept_later.status_code, 400)

    def test_quote(self):
        _, item_id = self.submitted_request()
        lead_id = self.send_lead(item_id)
        response = self.photographer.post(
            f"{API}/supplier/leads/quote/", {"id": lead_id, "quoted_price": "21000.00"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], Lead.Status.QUOTED)
        self.assertEqual(response.data["quoted_price"], "21000.00")

    def test_expired_lead_cannot_be_answered(self):
        _, item_id = self.submitted_request()
        lead_id = self.send_lead(item_id)
        Lead.objects.filter(pk=lead_id).update(expires_at=timezone.now() - timedelta(minutes=1))
        response = self.photographer.post(f"{API}/supplier/leads/accept/", {"id": lead_id}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Lead.objects.get(pk=lead_id).status, Lead.Status.EXPIRED)

    def test_expire_leads_command(self):
        _, item_id = self.submitted_request()
        lead_id = self.send_lead(item_id)
        Lead.objects.filter(pk=lead_id).update(expires_at=timezone.now() - timedelta(hours=1))
        out = StringIO()
        call_command("expire_leads", stdout=out)
        self.assertIn("Expired 1 lead(s).", out.getvalue())
        self.assertEqual(Lead.objects.get(pk=lead_id).status, Lead.Status.EXPIRED)

    def test_accept_needs_running_subscription(self):
        _, item_id = self.submitted_request()
        lead_id = self.send_lead(item_id)
        for subscription in SupplierSubscription.objects.filter(supplier=self.photo_supplier):
            cancel_subscription(subscription, reason="test")
        response = self.photographer.post(f"{API}/supplier/leads/accept/", {"id": lead_id}, format="json")
        self.assertEqual(response.status_code, 400)
        # Declining still works without a plan.
        decline = self.photographer.post(
            f"{API}/supplier/leads/decline/", {"id": lead_id, "reason": "Plan ended"}, format="json"
        )
        self.assertEqual(decline.status_code, 200)


# ===========================================================================
# 5. Connect, confirm, job done
# ===========================================================================

class ConnectTests(BaseTest):
    def test_cannot_connect_unanswered_lead(self):
        _, item_id = self.submitted_request()
        lead_id = self.send_lead(item_id)
        response = self.admin.post(f"{API}/admin/requests/connect/", {"lead_id": lead_id}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_connect_shares_contacts_both_ways(self):
        request_id, lead_id = self.connected_request()
        connection = Connection.objects.get(lead_id=lead_id)
        self.assertEqual(connection.agreed_price, Decimal("22000.00"))  # taken from the quote
        self.assertTrue(AuditLog.objects.filter(action="request.connect").exists())

        customer_view = self.customer.post(f"{API}/customer/requests/detail/", {"id": request_id}, format="json")
        supplier_contact = customer_view.data["connections"][0]["supplier"]
        self.assertEqual(supplier_contact["business_name"], "Shree Photo")
        self.assertEqual(supplier_contact["email"], "photo@test.com")

        supplier_view = self.photographer.post(f"{API}/supplier/leads/detail/", {"id": lead_id}, format="json")
        self.assertEqual(supplier_view.data["connection"]["customer"]["email"], "customer@test.com")

    def test_cannot_connect_twice(self):
        _, lead_id = self.connected_request()
        again = self.admin.post(f"{API}/admin/requests/connect/", {"lead_id": lead_id}, format="json")
        self.assertEqual(again.status_code, 400)

    def test_confirm_needs_a_connection(self):
        request_id, item_id = self.submitted_request()
        self.send_lead(item_id)
        response = self.customer.post(f"{API}/customer/requests/confirm/", {"id": request_id}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_full_flow_to_completed(self):
        request_id, lead_id = self.connected_request()

        too_early = self.photographer.post(f"{API}/supplier/leads/mark-done/", {"id": lead_id}, format="json")
        self.assertEqual(too_early.status_code, 400)  # request not CONFIRMED yet

        confirm = self.customer.post(f"{API}/customer/requests/confirm/", {"id": request_id}, format="json")
        self.assertEqual(confirm.status_code, 200, confirm.data)
        self.assertEqual(confirm.data["status"], Status.CONFIRMED)

        done = self.photographer.post(f"{API}/supplier/leads/mark-done/", {"id": lead_id}, format="json")
        self.assertEqual(done.status_code, 200, done.data)
        self.assertIsNotNone(done.data["connection"]["job_done_at"])
        twice = self.photographer.post(f"{API}/supplier/leads/mark-done/", {"id": lead_id}, format="json")
        self.assertEqual(twice.status_code, 400)

        completed = self.admin.post(
            f"{API}/admin/requests/change-status/", {"id": request_id, "status": "COMPLETED"}, format="json"
        )
        self.assertEqual(completed.status_code, 200, completed.data)
        self.assertIsNotNone(completed.data["completed_at"])

        statuses = [row["to_status"] for row in completed.data["history"]]
        for expected in (Status.SUBMITTED, Status.SUPPLIERS_CONTACTED, Status.CONFIRMED, Status.COMPLETED):
            self.assertIn(expected, statuses)

    def test_mark_done_without_connection(self):
        _, item_id = self.submitted_request()
        lead_id = self.send_lead(item_id)
        response = self.photographer.post(f"{API}/supplier/leads/mark-done/", {"id": lead_id}, format="json")
        self.assertEqual(response.status_code, 409)


# ===========================================================================
# Runner
# ===========================================================================

def run():
    import logging

    from django.test.runner import DiscoverRunner

    logging.getLogger("django.request").setLevel(logging.ERROR)  # hide expected 4xx warnings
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
    print(f"BATCH 3 RESULT: {result.testsRun - failed}/{result.testsRun} passed")
    print("ALL TESTS PASSED" if failed == 0 else f"{failed} TEST(S) FAILED - paste this output back")
    print("=" * 60)
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    run()
