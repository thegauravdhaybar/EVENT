"""
Batch 10 tests: one sign-up for everyone + locations app
  1. auth/register/ makes a customer (with a customer profile); the old role URLs are gone
  2. a customer applies as a supplier (POST supplier/profile/): account becomes
     SUPPLIER, gets new tokens, keeps the customer side; admins are told
  3. a supplier uses the customer APIs (profile, requests, notifications, support)
  4. support tickets are kept apart by side (customer view / supplier view)
  5. a supplier never gets a lead for their own event request
  6. the location master lives in the locations app; same tables, same URLs

Run from the project folder (where manage.py is):

    python scripts/test_batch_10.py

To run every batch one after another:   python scripts/test_all.py
"""
import os
import sys
import tempfile
import unittest
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.apps import apps  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.test import TestCase, override_settings  # noqa: E402
from django.utils import timezone  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402
from rest_framework_simplejwt.tokens import AccessToken  # noqa: E402

from accounts.models import CustomerProfile, SupplierProfile, User  # noqa: E402
from event_requests.models import EventRequest, Lead  # noqa: E402
from events.models import Category, EventType  # noqa: E402
from listings.models import Listing  # noqa: E402
from locations.models import City, Pincode, State  # noqa: E402
from notifications.models import Notification  # noqa: E402
from subscriptions.models import SubscriptionPlan, SupplierSubscription  # noqa: E402
from subscriptions.services import activate_subscription  # noqa: E402
from support.models import Ticket  # noqa: E402

API = "/api/v1"
PASSWORD = "Str0ng!Passw0rd"

TEST_MEDIA_ROOT = tempfile.mkdtemp(prefix="event_test_media_")
LOCAL_STORAGE = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": TEST_MEDIA_ROOT, "base_url": "/media/", "allow_overwrite": True},
    },
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


def make_user(email, role=User.Role.CUSTOMER, **extra):
    return User.objects.create_user(email=email, password=PASSWORD, role=role, **extra)


def client_for(user):
    client = APIClient()
    response = client.post(f"{API}/auth/login/", {"email": user.email, "password": PASSWORD}, format="json")
    assert response.status_code == 200, response.data
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
    return client


def future(days=30):
    return (timezone.localdate() + timedelta(days=days)).isoformat()


@override_settings(STORAGES=LOCAL_STORAGE, MEDIA_ROOT=TEST_MEDIA_ROOT, REGISTER_OTP_REQUIRED=False)
class BaseTest(TestCase):
    def setUp(self):
        cache.clear()
        self.state = State.objects.create(name="Maharashtra", code="MH", gst_code="27")
        self.pune = City.objects.create(name="Pune", state=self.state)
        self.photography = Category.objects.create(name="Photography")
        self.marriage = EventType.objects.create(name="Marriage")
        self.admin_user = User.objects.create_superuser(email="admin@test.com", password=PASSWORD)
        self.admin = client_for(self.admin_user)

    def register(self, email, url="auth/register/", **extra):
        body = {"email": email, "password": PASSWORD, **extra}
        return APIClient().post(f"{API}/{url}", body, format="json")

    def apply(self, client, **overrides):
        body = {"business_name": "Shree Photo", "city_id": self.pune.id, "pincode": "411045", **overrides}
        return client.post(f"{API}/supplier/profile/", body, format="json")

    def approved_supplier_with_listing(self, client, user):
        """Apply, then admin approves, a plan runs and one live listing serves Pune."""
        self.assertEqual(self.apply(client).status_code, 201)
        profile = SupplierProfile.objects.get(user=user)
        profile.approval_status = SupplierProfile.ApprovalStatus.APPROVED
        profile.save()
        plan = SubscriptionPlan.objects.create(name=f"Plan {user.pk}", duration_months=1,
                                               price=Decimal("499.00"), max_active_listings=5)
        activate_subscription(supplier=profile, plan=plan, source=SupplierSubscription.Source.MANUAL)
        listing = Listing.objects.create(supplier=profile, category=self.photography, title="Wedding Photos",
                                         price=Decimal("25000.00"), status=Listing.Status.APPROVED)
        listing.cities.set([self.pune])
        return profile, listing

    def submitted_request(self, client, **item_extra):
        created = client.post(f"{API}/customer/requests/create/", {
            "event_type_id": self.marriage.id, "event_date": future(), "city_id": self.pune.id,
            "venue": "Lawns", "venue_pincode": "411045", "guest_count": 100,
        }, format="json")
        assert created.status_code == 201, created.data
        added = client.post(f"{API}/customer/requests/items/add/",
                            {"request_id": created.data["id"], "category_id": self.photography.id, **item_extra},
                            format="json")
        if added.status_code != 201:
            return created.data["id"], None, added
        submit = client.post(f"{API}/customer/requests/submit/", {"id": created.data["id"]}, format="json")
        assert submit.status_code == 200, submit.data
        return created.data["id"], added.data["items"][0]["id"], added


# ===========================================================================
# 1. One sign-up
# ===========================================================================

class RegisterTests(BaseTest):
    def test_register_makes_a_customer_with_a_profile(self):
        response = self.register("asha@test.com", full_name="Asha Patil")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["role"], "CUSTOMER")
        self.assertTrue(response.data["is_customer"])
        self.assertFalse(response.data["is_supplier"])
        self.assertIsNone(response.data["supplier_status"])
        self.assertEqual(CustomerProfile.objects.get(user__email="asha@test.com").full_name, "Asha Patil")

    def test_old_register_urls_are_gone(self):
        for url in ("auth/register/customer/", "auth/register/supplier/"):
            self.assertEqual(self.register("old@test.com", url=url).status_code, 404)

    def test_login_answer_has_the_new_flags(self):
        self.register("asha@test.com")
        response = APIClient().post(f"{API}/auth/login/", {"email": "asha@test.com", "password": PASSWORD},
                                    format="json")
        self.assertEqual(response.status_code, 200)
        for key in ("is_customer", "is_supplier", "supplier_status"):
            self.assertIn(key, response.data["user"])


# ===========================================================================
# 2. Apply as a supplier
# ===========================================================================

class ApplyTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.user = make_user("asha@test.com")
        CustomerProfile.objects.create(user=self.user, full_name="Asha")
        self.client_ = client_for(self.user)

    def test_customer_cannot_use_supplier_apis_before_applying(self):
        self.assertEqual(self.client_.get(f"{API}/supplier/profile/").status_code, 403)
        self.assertEqual(self.client_.post(f"{API}/supplier/listings/search/", {}, format="json").status_code, 403)

    def test_apply_labels_the_account_supplier(self):
        response = self.apply(self.client_)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["approval_status"], "PENDING")
        self.assertEqual(response.data["user"]["role"], "SUPPLIER")
        self.assertEqual(response.data["user"]["supplier_status"], "PENDING")
        self.user.refresh_from_db()
        self.assertEqual(self.user.role, User.Role.SUPPLIER)
        # The customer profile stays.
        self.assertTrue(CustomerProfile.objects.filter(user=self.user, full_name="Asha").exists())

    def test_apply_gives_new_tokens_with_the_new_role(self):
        response = self.apply(self.client_)
        tokens = response.data["tokens"]
        self.assertEqual(AccessToken(tokens["access"]).get("user_id"), str(self.user.pk))
        fresh = APIClient()
        fresh.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        self.assertEqual(fresh.get(f"{API}/supplier/profile/").status_code, 200)

    def test_old_token_works_on_supplier_apis_after_applying(self):
        # Permissions read the role from the database, not from the token.
        self.apply(self.client_)
        self.assertEqual(self.client_.get(f"{API}/supplier/profile/").status_code, 200)
        self.assertEqual(self.client_.get(f"{API}/supplier/kyc-documents/").status_code, 200)

    def test_apply_twice_is_refused(self):
        self.assertEqual(self.apply(self.client_).status_code, 201)
        self.assertEqual(self.apply(self.client_).status_code, 409)

    def test_apply_checks_the_form(self):
        response = self.client_.post(f"{API}/supplier/profile/", {"business_name": "X"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.assertEqual(self.user.role, User.Role.CUSTOMER)

    def test_admins_are_told(self):
        self.apply(self.client_)
        self.assertTrue(Notification.objects.filter(user=self.admin_user, kind="supplier.applied").exists())

    def test_admin_cannot_apply(self):
        response = self.apply(self.admin)
        self.assertEqual(response.status_code, 403)

    def test_me_shows_supplier_status(self):
        self.apply(self.client_)
        me = self.client_.get(f"{API}/auth/me/")
        self.assertEqual(me.data["supplier_status"], "PENDING")
        self.assertTrue(me.data["is_customer"])
        self.assertTrue(me.data["is_supplier"])


# ===========================================================================
# 3 + 4. A supplier on the customer side
# ===========================================================================

class SupplierAsCustomerTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.user = make_user("asha@test.com")
        CustomerProfile.objects.create(user=self.user)
        self.api = client_for(self.user)
        self.profile, self.listing = self.approved_supplier_with_listing(self.api, self.user)

    def test_supplier_uses_customer_profile(self):
        self.assertEqual(self.api.get(f"{API}/customer/profile/").status_code, 200)
        response = self.api.patch(f"{API}/customer/profile/", {"full_name": "Asha P"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["full_name"], "Asha P")

    def test_supplier_creates_and_submits_a_request(self):
        request_id, item_id, _ = self.submitted_request(self.api)
        self.assertIsNotNone(item_id)
        self.assertEqual(EventRequest.objects.get(pk=request_id).customer, self.user)
        mine = self.api.post(f"{API}/customer/requests/search/", {}, format="json")
        self.assertEqual(mine.data["count"], 1)

    def test_supplier_uses_both_notification_prefixes(self):
        self.assertEqual(self.api.post(f"{API}/customer/notifications/search/", {}, format="json").status_code, 200)
        self.assertEqual(self.api.post(f"{API}/supplier/notifications/search/", {}, format="json").status_code, 200)

    def test_support_tickets_stay_on_their_side(self):
        body = {"subject": "Help", "category": Ticket.Category.OTHER, "message": "Hi"}
        as_customer = self.api.post(f"{API}/customer/support/tickets/create/", body, format="json")
        self.assertEqual(as_customer.status_code, 201, as_customer.data)
        as_supplier = self.api.post(f"{API}/supplier/support/tickets/create/", body, format="json")
        self.assertEqual(as_supplier.status_code, 201, as_supplier.data)
        self.assertEqual(Ticket.objects.get(pk=as_customer.data["id"]).role, "CUSTOMER")
        self.assertEqual(Ticket.objects.get(pk=as_supplier.data["id"]).role, "SUPPLIER")

        customer_list = self.api.post(f"{API}/customer/support/tickets/search/", {}, format="json")
        self.assertEqual([t["id"] for t in customer_list.data["results"]], [as_customer.data["id"]])
        supplier_list = self.api.post(f"{API}/supplier/support/tickets/search/", {}, format="json")
        self.assertEqual([t["id"] for t in supplier_list.data["results"]], [as_supplier.data["id"]])
        # A ticket from one side is not found from the other side.
        other = self.api.post(f"{API}/supplier/support/tickets/detail/", {"id": as_customer.data["id"]},
                              format="json")
        self.assertEqual(other.status_code, 404)

    def test_customer_ticket_about_own_request(self):
        request_id, _, _ = self.submitted_request(self.api)
        body = {"subject": "About my event", "category": Ticket.Category.OTHER, "message": "Hi",
                "request_id": request_id}
        response = self.api.post(f"{API}/customer/support/tickets/create/", body, format="json")
        self.assertEqual(response.status_code, 201, response.data)

    def test_rejected_or_blocked_supplier_keeps_customer_side(self):
        self.profile.approval_status = SupplierProfile.ApprovalStatus.BLOCKED
        self.profile.save()
        self.assertEqual(self.api.post(f"{API}/customer/requests/search/", {}, format="json").status_code, 200)


# ===========================================================================
# 5. No leads for your own request
# ===========================================================================

class OwnRequestTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.user = make_user("asha@test.com")
        CustomerProfile.objects.create(user=self.user)
        self.api = client_for(self.user)
        self.profile, self.listing = self.approved_supplier_with_listing(self.api, self.user)

        other = make_user("other@test.com")
        CustomerProfile.objects.create(user=other)
        self.other_api = client_for(other)
        self.other_profile, self.other_listing = self.approved_supplier_with_listing(self.other_api, other)

    def test_cannot_pick_own_listing_as_preferred(self):
        _, item_id, added = self.submitted_request(self.api, preferred_listing_id=self.listing.id)
        self.assertIsNone(item_id)
        self.assertEqual(added.status_code, 400)
        self.assertIn("preferred_listing_id", added.data["errors"])

    def test_can_pick_someone_elses_listing(self):
        _, item_id, added = self.submitted_request(self.api, preferred_listing_id=self.other_listing.id)
        self.assertEqual(added.status_code, 201, added.data)

    def test_own_listing_not_suggested(self):
        _, item_id, _ = self.submitted_request(self.api)
        response = self.admin.post(f"{API}/admin/requests/suggest-suppliers/", {"item_id": item_id}, format="json")
        self.assertEqual(response.status_code, 200)
        ids = [row["listing_id"] for row in response.data]
        self.assertIn(self.other_listing.id, ids)
        self.assertNotIn(self.listing.id, ids)

    def test_admin_cannot_send_lead_to_own_listing(self):
        _, item_id, _ = self.submitted_request(self.api)
        response = self.admin.post(f"{API}/admin/requests/send-to-suppliers/",
                                   {"item_id": item_id, "listing_ids": [self.listing.id]}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Lead.objects.filter(supplier=self.profile).exists())

    def test_others_still_get_leads(self):
        _, item_id, _ = self.submitted_request(self.api)
        response = self.admin.post(f"{API}/admin/requests/send-to-suppliers/",
                                   {"item_id": item_id, "listing_ids": [self.other_listing.id]}, format="json")
        self.assertEqual(response.status_code, 201, response.data)


# ===========================================================================
# 6. Locations app
# ===========================================================================

class LocationsAppTests(BaseTest):
    def test_models_belong_to_locations_and_keep_tables(self):
        for name, table in (("State", "events_state"), ("City", "events_city"), ("Pincode", "events_pincode")):
            model = apps.get_model("locations", name)
            self.assertEqual(model._meta.db_table, table)
        with self.assertRaises(LookupError):
            apps.get_model("events", "City")

    def test_links_point_to_locations_city(self):
        from accounts.models import CustomerProfile as CP

        self.assertIs(CP._meta.get_field("city").related_model, City)
        self.assertIs(EventRequest._meta.get_field("city").related_model, City)
        self.assertIs(Listing._meta.get_field("cities").related_model, City)

    def test_same_urls_still_answer(self):
        Pincode.objects.create(code="411045", city=self.pune, area_name="Baner")
        anon = APIClient()
        self.assertEqual(anon.get(f"{API}/catalog/states/").status_code, 200)
        cities = anon.post(f"{API}/catalog/cities/search/", {"state_id": self.state.id}, format="json")
        self.assertEqual(cities.data["count"], 1)
        lookup = anon.post(f"{API}/catalog/pincodes/lookup/", {"pincode": "411045"}, format="json")
        self.assertTrue(lookup.data["found"])
        self.assertEqual(self.admin.get(f"{API}/admin/catalog/cities/").status_code, 200)
        self.assertEqual(self.admin.get(f"{API}/admin/catalog/states/csv-sample/").status_code, 200)
        created = self.admin.post(f"{API}/admin/catalog/cities/create/",
                                  {"name": "Nashik", "state_id": self.state.id}, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(anon.get(f"{API}/catalog/categories/").status_code, 200)


def run():
    import logging

    from django.test.runner import DiscoverRunner

    for name in ("django.request", "notifications", "config.housekeeping"):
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

    failed = len(result.failures) + len(result.errors)
    print("\n" + "=" * 60)
    print(f"BATCH 10 RESULT: {result.testsRun - failed}/{result.testsRun} passed")
    print("ALL TESTS PASSED" if failed == 0 else f"{failed} TEST(S) FAILED - paste this output back")
    print("=" * 60)
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    run()
