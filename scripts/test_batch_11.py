"""
Batch 11 tests: venue type master + optional venue type on event requests
  1. admin manages venue types (5 APIs): duplicate names refused, delete refused while in use
  2. public GET catalog/venue-types/ shows only active ones (empty until admin adds some)
  3. customer create / update / detail accept and return an optional venue_type; null clears it
  4. inactive or unknown venue types are refused; submit works without a venue type
  5. admin requests/update/ sets or clears it, detail returns it
  6. supplier lead detail shows the venue type name
  7. the admin requests CSV export has a venue_type column

Run from the project folder (where manage.py is):

    python scripts/test_batch_11.py

To run every batch one after another:   python scripts/test_all.py
"""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.core.cache import cache  # noqa: E402
from django.test import TestCase, override_settings  # noqa: E402
from django.utils import timezone  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from accounts.models import CustomerProfile, SupplierProfile, User  # noqa: E402
from event_requests.models import EventRequest, Lead  # noqa: E402
from events.models import Category, EventType, VenueType  # noqa: E402
from locations.models import City, Pincode, State  # noqa: E402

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


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def client_for(user):
    client = APIClient()
    response = client.post(f"{API}/auth/login/", {"email": user.email, "password": PASSWORD}, format="json")
    assert response.status_code == 200, response.data
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
    return client


def future(days=30):
    return (timezone.localdate() + timedelta(days=days)).isoformat()


def csv_text(response):
    return b"".join(response.streaming_content).decode("utf-8-sig")


@override_settings(STORAGES=LOCAL_STORAGE, MEDIA_ROOT=TEST_MEDIA_ROOT)
class BaseTest(TestCase):
    def setUp(self):
        cache.clear()
        mh = State.objects.create(name="Maharashtra", code="MH", gst_code="27")
        self.pune = City.objects.create(name="Pune", state=mh)
        Pincode.objects.create(code="411045", city=self.pune, area_name="Baner")
        self.photography = Category.objects.create(name="Photography")
        self.marriage = EventType.objects.create(name="Marriage")

        self.admin_user = User.objects.create_superuser(email="admin@test.com", password=PASSWORD)
        self.customer_user = User.objects.create_user(
            email="customer@test.com", password=PASSWORD, role=User.Role.CUSTOMER, phone="+919811111111",
        )
        CustomerProfile.objects.create(user=self.customer_user, full_name="Priya Shah")
        self.admin = client_for(self.admin_user)
        self.customer = client_for(self.customer_user)
        self.anon = APIClient()
        cache.clear()

    def new_venue_type(self, name="Banquet hall", **extra):
        response = self.admin.post(f"{API}/admin/catalog/venue-types/create/", {"name": name, **extra}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def create_request(self, **extra):
        body = {"event_type_id": self.marriage.id, "event_date": future(), "city_id": self.pune.id, **extra}
        return self.customer.post(f"{API}/customer/requests/create/", body, format="json")


# ===========================================================================
# 1-2. Venue type master
# ===========================================================================

class VenueTypeMasterTests(BaseTest):
    def test_nothing_is_seeded(self):
        self.assertEqual(self.anon.get(f"{API}/catalog/venue-types/").data, [])
        self.assertEqual(self.admin.get(f"{API}/admin/catalog/venue-types/").data, [])

    def test_admin_crud(self):
        created = self.new_venue_type("  Lawn ", icon="park", sort_order=2)
        self.assertEqual((created["name"], created["icon"], created["sort_order"], created["is_active"]),
                         ("Lawn", "park", 2, True))
        venue_id = created["id"]

        detail = self.admin.post(f"{API}/admin/catalog/venue-types/detail/", {"id": venue_id}, format="json")
        self.assertEqual(detail.data["name"], "Lawn")

        updated = self.admin.post(f"{API}/admin/catalog/venue-types/update/",
                                  {"id": venue_id, "name": "Open lawn"}, format="json")
        self.assertEqual(updated.status_code, 200)
        self.assertEqual((updated.data["name"], updated.data["icon"]), ("Open lawn", "park"))

        deleted = self.admin.post(f"{API}/admin/catalog/venue-types/delete/", {"id": venue_id}, format="json")
        self.assertEqual(deleted.status_code, 200)
        self.assertFalse(VenueType.objects.exists())

    def test_duplicate_name_refused(self):
        self.new_venue_type("Hotel")
        response = self.admin.post(f"{API}/admin/catalog/venue-types/create/", {"name": "hotel"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("name", response.data["errors"])

    def test_delete_refused_while_used(self):
        venue = self.new_venue_type()
        self.assertEqual(self.create_request(venue_type_id=venue["id"]).status_code, 201)
        response = self.admin.post(f"{API}/admin/catalog/venue-types/delete/", {"id": venue["id"]}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertTrue(VenueType.objects.filter(pk=venue["id"]).exists())

    def test_public_list_only_active_and_sorted(self):
        self.new_venue_type("Lawn", sort_order=2)
        self.new_venue_type("Banquet hall", sort_order=1)
        self.new_venue_type("Old", is_active=False)
        response = self.anon.get(f"{API}/catalog/venue-types/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["name"] for row in response.data], ["Banquet hall", "Lawn"])
        self.assertEqual(set(response.data[0]), {"id", "name", "icon", "sort_order"})
        self.assertEqual(len(self.admin.get(f"{API}/admin/catalog/venue-types/").data), 3)

    def test_only_admin_can_manage(self):
        for client in (self.customer, self.anon):
            self.assertIn(client.get(f"{API}/admin/catalog/venue-types/").status_code, (401, 403))
            response = client.post(f"{API}/admin/catalog/venue-types/create/", {"name": "X"}, format="json")
            self.assertIn(response.status_code, (401, 403))


# ===========================================================================
# 3-4. Customer requests
# ===========================================================================

class CustomerRequestTests(BaseTest):
    def test_optional_on_create(self):
        response = self.create_request()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIsNone(response.data["venue_type"])

    def test_create_update_clear(self):
        hall = self.new_venue_type("Banquet hall")
        lawn = self.new_venue_type("Lawn")
        created = self.create_request(venue_type_id=hall["id"])
        self.assertEqual(created.data["venue_type"], {"id": hall["id"], "name": "Banquet hall"})
        request_id = created.data["id"]

        updated = self.customer.post(f"{API}/customer/requests/update/",
                                     {"id": request_id, "venue_type_id": lawn["id"]}, format="json")
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.data["venue_type"]["name"], "Lawn")

        detail = self.customer.post(f"{API}/customer/requests/detail/", {"id": request_id}, format="json")
        self.assertEqual(detail.data["venue_type"]["id"], lawn["id"])

        cleared = self.customer.post(f"{API}/customer/requests/update/",
                                     {"id": request_id, "venue_type_id": None}, format="json")
        self.assertIsNone(cleared.data["venue_type"])
        self.assertIsNone(EventRequest.objects.get(pk=request_id).venue_type_id)

    def test_inactive_or_unknown_refused(self):
        old = self.new_venue_type("Old", is_active=False)
        for bad_id in (old["id"], 99999):
            response = self.create_request(venue_type_id=bad_id)
            self.assertEqual(response.status_code, 400)
            self.assertIn("venue_type_id", response.data["errors"])

    def test_submit_without_venue_type(self):
        request_id = self.create_request(venue_pincode="411045").data["id"]
        self.customer.post(f"{API}/customer/requests/items/add/",
                           {"request_id": request_id, "category_id": self.photography.id}, format="json")
        response = self.customer.post(f"{API}/customer/requests/submit/", {"id": request_id}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], "SUBMITTED")


# ===========================================================================
# 5-7. Admin, supplier, export
# ===========================================================================

class AdminSupplierExportTests(BaseTest):
    def submitted_request(self, venue_type=None):
        event_request = EventRequest.objects.create(
            customer=self.customer_user, event_type=self.marriage, event_date=timezone.localdate() + timedelta(days=30),
            city=self.pune, venue="Royal Hall", venue_pincode="411045", guest_count=200,
            status=EventRequest.Status.SUBMITTED, submitted_at=timezone.now(), venue_type=venue_type,
        )
        event_request.items.create(category=self.photography)
        return event_request

    def test_admin_update_and_detail(self):
        hall = VenueType.objects.create(name="Banquet hall")
        event_request = self.submitted_request()
        response = self.admin.post(f"{API}/admin/requests/update/",
                                   {"id": event_request.id, "venue_type_id": hall.id, "note": "Customer called"},
                                   format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["venue_type"], {"id": hall.id, "name": "Banquet hall"})

        detail = self.admin.post(f"{API}/admin/requests/detail/", {"id": event_request.id}, format="json")
        self.assertEqual(detail.data["venue_type"]["name"], "Banquet hall")

        cleared = self.admin.post(f"{API}/admin/requests/update/",
                                  {"id": event_request.id, "venue_type_id": None, "note": "Not sure yet"},
                                  format="json")
        self.assertIsNone(cleared.data["venue_type"])

        hall.is_active = False
        hall.save()
        refused = self.admin.post(f"{API}/admin/requests/update/",
                                  {"id": event_request.id, "venue_type_id": hall.id, "note": "x"}, format="json")
        self.assertEqual(refused.status_code, 400)
        self.assertIn("venue_type_id", refused.data["errors"])

    def test_supplier_lead_detail(self):
        supplier_user = User.objects.create_user(
            email="supplier@test.com", password=PASSWORD, role=User.Role.SUPPLIER, phone="+919822222222",
        )
        supplier = SupplierProfile.objects.create(
            user=supplier_user, business_name="Snap Studio", city=self.pune, pincode="411045",
            approval_status=SupplierProfile.ApprovalStatus.APPROVED,
        )
        supplier_client = client_for(supplier_user)
        leads = []
        for venue_type in (VenueType.objects.create(name="Lawn"), None):
            event_request = self.submitted_request(venue_type)
            leads.append(Lead.objects.create(request_item=event_request.items.get(), supplier=supplier,
                                             expires_at=timezone.now() + timedelta(days=1)))

        with_type = supplier_client.post(f"{API}/supplier/leads/detail/", {"id": leads[0].id}, format="json")
        self.assertEqual(with_type.status_code, 200, with_type.data)
        self.assertEqual(with_type.data["venue_type"], "Lawn")
        without = supplier_client.post(f"{API}/supplier/leads/detail/", {"id": leads[1].id}, format="json")
        self.assertIsNone(without.data["venue_type"])

    def test_requests_export_has_venue_type(self):
        self.submitted_request(VenueType.objects.create(name="Farmhouse"))
        self.submitted_request()
        response = self.admin.post(f"{API}/admin/exports/requests/", {}, format="json")
        self.assertEqual(response.status_code, 200)
        lines = csv_text(response).strip().splitlines()
        header = lines[0].split(",")
        column = header.index("venue_type")
        self.assertEqual(header[column + 1], "venue_pincode")
        values = sorted(line.split(",")[column] for line in lines[1:])
        self.assertEqual(values, ["", "Farmhouse"])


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
    print(f"BATCH 11 RESULT: {result.testsRun - failed}/{result.testsRun} passed")
    print("ALL TESTS PASSED" if failed == 0 else f"{failed} TEST(S) FAILED - paste this output back")
    print("=" * 60)
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    run()
