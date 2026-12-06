"""
Batch 7 tests: location master (State -> City -> Pincode)
  1. public dropdown APIs: states, cities of a state, pincode lookup
  2. admin CRUD: states, cities (with state_id), pincodes
  3. admin bulk insert (JSON), CSV upload and CSV sample download
  4. event request venue: address, landmark, pincode (checked against the city)
  5. customer and supplier profiles: city from the master + pincode
  6. site-wide location filter: state_id / city_id on browse, search and lists
  7. invoice, export and seed data with the location
  8. URL rules for the new APIs

Run from the project folder (where manage.py is):

    python scripts/test_batch_7.py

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

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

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
from event_requests.models import Connection, EventRequest, Lead  # noqa: E402
from events.models import Category, EventType  # noqa: E402
from locations.models import City, Pincode, State  # noqa: E402
from listings.models import Listing  # noqa: E402
from payments.models import PaymentOrder  # noqa: E402
from payments.services import invoice_data  # noqa: E402
from subscriptions.models import SubscriptionPlan, SupplierSubscription  # noqa: E402
from subscriptions.services import activate_subscription  # noqa: E402

PASSWORD = "Str0ng!Passw0rd"
API = "/api/v1"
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

def make_user(email, role=User.Role.CUSTOMER, **extra):
    return User.objects.create_user(email=email, password=PASSWORD, role=role, **extra)


def make_admin(email="admin@test.com"):
    return User.objects.create_superuser(email=email, password=PASSWORD)


def make_customer(email="customer@test.com"):
    user = make_user(email, phone="+919811111111", first_name="Priya", last_name="Shah")
    CustomerProfile.objects.create(user=user, full_name="Priya Shah")
    return user


def make_supplier(email, name, city, with_plan=True):
    user = make_user(email, role=User.Role.SUPPLIER, phone="+919822222222")
    profile = SupplierProfile.objects.create(
        user=user, business_name=name, city=city, pincode="411045",
        approval_status=SupplierProfile.ApprovalStatus.APPROVED,
    )
    if with_plan:
        plan = SubscriptionPlan.objects.create(
            name=f"Plan {email}", duration_months=1, price=Decimal("499.00"), max_active_listings=5
        )
        activate_subscription(supplier=profile, plan=plan, source=SupplierSubscription.Source.MANUAL)
    return user, profile


def make_listing(supplier, category, cities, title, price="20000"):
    listing = Listing.objects.create(
        supplier=supplier, category=category, title=title, price=Decimal(price), status=Listing.Status.APPROVED,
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


def csv_file(text, name="data.csv"):
    return SimpleUploadedFile(name, text.encode("utf-8-sig"), content_type="text/csv")


def csv_text(response):
    return b"".join(response.streaming_content).decode("utf-8-sig")


@override_settings(STORAGES=LOCAL_STORAGE, MEDIA_ROOT=TEST_MEDIA_ROOT)
class BaseTest(TestCase):
    def setUp(self):
        cache.clear()
        self.mh = State.objects.create(name="Maharashtra", code="MH", gst_code="27")
        self.ga = State.objects.create(name="Goa", code="GA", gst_code="30")
        self.pune = City.objects.create(name="Pune", state=self.mh)
        self.mumbai = City.objects.create(name="Mumbai", state=self.mh)
        self.panaji = City.objects.create(name="Panaji", state=self.ga)
        self.baner = Pincode.objects.create(code="411045", city=self.pune, area_name="Baner")
        Pincode.objects.create(code="400001", city=self.mumbai, area_name="Fort")

        self.photography = Category.objects.create(name="Photography")
        self.catering = Category.objects.create(name="Catering")
        self.marriage = EventType.objects.create(name="Marriage")

        self.admin_user = make_admin()
        self.customer_user = make_customer()
        self.admin = client_for(self.admin_user)
        self.customer = client_for(self.customer_user)
        self.anon = APIClient()
        cache.clear()


# ===========================================================================
# 1. Public dropdown APIs
# ===========================================================================

class PublicDropdownTests(BaseTest):
    def test_states_list_only_active(self):
        State.objects.create(name="Old State", code="OS", is_active=False)
        response = self.anon.get(f"{API}/catalog/states/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["code"] for row in response.data], ["GA", "MH"])
        self.assertEqual(response.data[1]["gst_code"], "27")

    def test_cities_filtered_by_state(self):
        response = self.anon.post(f"{API}/catalog/cities/search/", {"state_id": self.mh.id}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["name"] for row in response.data["results"]], ["Mumbai", "Pune"])
        first = response.data["results"][0]
        self.assertEqual((first["state"], first["state_id"], first["state_code"]), ("Maharashtra", self.mh.id, "MH"))
        self.assertEqual(response.data["page_size"], 100)

    def test_city_search_text_and_inactive_hidden(self):
        self.mumbai.is_active = False
        self.mumbai.save()
        response = self.anon.post(f"{API}/catalog/cities/search/", {"state_id": self.mh.id}, format="json")
        self.assertEqual([row["name"] for row in response.data["results"]], ["Pune"])
        response = self.anon.post(f"{API}/catalog/cities/search/", {"search": "pan"}, format="json")
        self.assertEqual([row["name"] for row in response.data["results"]], ["Panaji"])

    def test_cities_of_an_inactive_state_are_hidden(self):
        self.ga.is_active = False
        self.ga.save()
        response = self.anon.post(f"{API}/catalog/cities/search/", {"state_id": self.ga.id}, format="json")
        self.assertEqual(response.data["count"], 0)

    def test_old_city_list_shows_state(self):
        response = self.anon.get(f"{API}/catalog/cities/")
        self.assertEqual(response.data[0]["state_code"], "MH")

    def test_pincode_lookup(self):
        response = self.anon.post(f"{API}/catalog/pincodes/lookup/", {"pincode": "411045"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["found"])
        row = response.data["results"][0]
        self.assertEqual((row["city"], row["city_id"], row["state"], row["area_name"]),
                         ("Pune", self.pune.id, "Maharashtra", "Baner"))

    def test_pincode_lookup_not_found_and_invalid(self):
        response = self.anon.post(f"{API}/catalog/pincodes/lookup/", {"pincode": "560001"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["found"])
        bad = self.anon.post(f"{API}/catalog/pincodes/lookup/", {"pincode": "041045"}, format="json")
        self.assertEqual(bad.status_code, 400)
        self.assertIn("pincode", bad.data["errors"])


# ===========================================================================
# 2. Admin CRUD
# ===========================================================================

class AdminCrudTests(BaseTest):
    def test_state_create_update_delete(self):
        created = self.admin.post(
            f"{API}/admin/catalog/states/create/", {"name": "Karnataka", "code": "ka", "gst_code": "29"}, format="json"
        )
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["code"], "KA")
        state_id = created.data["id"]
        updated = self.admin.post(
            f"{API}/admin/catalog/states/update/", {"id": state_id, "is_active": False}, format="json"
        )
        self.assertFalse(updated.data["is_active"])
        detail = self.admin.post(f"{API}/admin/catalog/states/detail/", {"id": state_id}, format="json")
        self.assertEqual(detail.data["name"], "Karnataka")
        deleted = self.admin.post(f"{API}/admin/catalog/states/delete/", {"id": state_id}, format="json")
        self.assertEqual(deleted.status_code, 200)
        actions = list(AuditLog.objects.filter(target_type="State").values_list("action", flat=True))
        self.assertCountEqual(actions, ["state.create", "state.update", "state.delete"])

    def test_state_duplicates_and_bad_gst_code(self):
        same_code = self.admin.post(
            f"{API}/admin/catalog/states/create/", {"name": "Other", "code": "mh"}, format="json"
        )
        self.assertEqual(same_code.status_code, 400)
        bad_gst = self.admin.post(
            f"{API}/admin/catalog/states/create/", {"name": "Kerala", "code": "KL", "gst_code": "3x"}, format="json"
        )
        self.assertEqual(bad_gst.status_code, 400)
        self.assertIn("gst_code", bad_gst.data["errors"])

    def test_state_with_cities_cannot_be_deleted(self):
        response = self.admin.post(f"{API}/admin/catalog/states/delete/", {"id": self.mh.id}, format="json")
        self.assertEqual(response.status_code, 409)

    def test_admin_list_shows_inactive_states(self):
        State.objects.create(name="Old State", code="OS", is_active=False)
        self.assertEqual(len(self.admin.get(f"{API}/admin/catalog/states/").data), 3)

    def test_city_needs_a_real_state(self):
        response = self.admin.post(
            f"{API}/admin/catalog/cities/create/", {"name": "Nagpur", "state_id": 9999}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("state_id", response.data["errors"])
        ok = self.admin.post(
            f"{API}/admin/catalog/cities/create/", {"name": "Nagpur", "state_id": self.mh.id}, format="json"
        )
        self.assertEqual(ok.status_code, 201)
        self.assertEqual(ok.data["state"], "Maharashtra")

    def test_admin_city_search(self):
        self.mumbai.is_active = False
        self.mumbai.save()
        response = self.admin.post(
            f"{API}/admin/catalog/cities/search/", {"state_id": self.mh.id, "is_active": False}, format="json"
        )
        self.assertEqual([row["name"] for row in response.data["results"]], ["Mumbai"])

    def test_pincode_crud_and_search(self):
        created = self.admin.post(
            f"{API}/admin/catalog/pincodes/create/",
            {"code": "411001", "city_id": self.pune.id, "area_name": "Pune GPO"}, format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["pincode"], "411001")
        duplicate = self.admin.post(
            f"{API}/admin/catalog/pincodes/create/",
            {"code": "411001", "city_id": self.pune.id, "area_name": "pune gpo"}, format="json",
        )
        self.assertEqual(duplicate.status_code, 400)
        found = self.admin.post(f"{API}/admin/catalog/pincodes/search/", {"pincode": "411"}, format="json")
        self.assertEqual(found.data["count"], 2)
        by_state = self.admin.post(f"{API}/admin/catalog/pincodes/search/", {"state_id": self.mh.id}, format="json")
        self.assertEqual(by_state.data["count"], 3)
        updated = self.admin.post(
            f"{API}/admin/catalog/pincodes/update/", {"id": created.data["id"], "area_name": "GPO"}, format="json"
        )
        self.assertEqual(updated.data["area_name"], "GPO")
        deleted = self.admin.post(f"{API}/admin/catalog/pincodes/delete/", {"id": created.data["id"]}, format="json")
        self.assertEqual(deleted.status_code, 200)

    def test_bad_pincode_is_refused(self):
        response = self.admin.post(
            f"{API}/admin/catalog/pincodes/create/", {"code": "12345", "city_id": self.pune.id}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("code", response.data["errors"])

    def test_location_admin_is_admin_only(self):
        for url in ("admin/catalog/states/create/", "admin/catalog/pincodes/search/",
                    "admin/catalog/cities/bulk-insert/"):
            self.assertEqual(self.customer.post(f"{API}/{url}", {}, format="json").status_code, 403, url)
        self.assertEqual(self.customer.get(f"{API}/admin/catalog/states/csv-sample/").status_code, 403)


# ===========================================================================
# 3. Bulk insert, CSV upload, CSV sample
# ===========================================================================

class BulkTests(BaseTest):
    def test_bulk_states_creates_and_updates(self):
        rows = [
            {"name": "Karnataka", "code": "KA", "gst_code": "29"},
            {"name": "Goa", "code": "GA", "gst_code": "30", "is_active": "false"},  # update
            {"name": "Maharashtra", "code": "MH", "gst_code": "27"},  # unchanged
        ]
        response = self.admin.post(f"{API}/admin/catalog/states/bulk-insert/", {"rows": rows}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual((response.data["created"], response.data["updated"]), (1, 1))
        self.assertTrue(State.objects.filter(code="KA", gst_code="29").exists())
        self.ga.refresh_from_db()
        self.assertFalse(self.ga.is_active)
        log = AuditLog.objects.get(action="states.bulk")
        self.assertEqual(log.after["created"], 1)

    def test_dry_run_saves_nothing(self):
        rows = [{"name": "Karnataka", "code": "KA", "gst_code": "29"}]
        response = self.admin.post(
            f"{API}/admin/catalog/states/bulk-insert/", {"rows": rows, "dry_run": True}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["created"], 1)
        self.assertFalse(State.objects.filter(code="KA").exists())
        self.assertFalse(AuditLog.objects.filter(action="states.bulk").exists())

    def test_any_error_saves_nothing_and_lists_every_row(self):
        rows = [
            {"name": "Nagpur", "state_code": "MH"},
            {"name": "", "state_code": "MH"},
            {"name": "Hubli", "state_code": "XX"},
            {"name": "nagpur", "state_code": "mh"},
        ]
        response = self.admin.post(f"{API}/admin/catalog/cities/bulk-insert/", {"rows": rows}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual([row["row"] for row in response.data["errors"]["rows"]], [2, 3, 4])
        self.assertIn("state_code", response.data["errors"]["rows"][1]["errors"])
        self.assertFalse(City.objects.filter(name="Nagpur").exists())

    def test_bulk_cities_by_state_code_or_name(self):
        rows = [{"name": "Nagpur", "state_code": "MH"}, {"name": "Margao", "state": "goa"}]
        response = self.admin.post(f"{API}/admin/catalog/cities/bulk-insert/", {"rows": rows}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(City.objects.get(name="Margao").state, self.ga)

    def test_bulk_pincodes_need_existing_city(self):
        rows = [
            {"pincode": "411001", "area_name": "Pune GPO", "city": "pune", "state_code": "MH"},
            {"pincode": "440001", "area_name": "Nagpur GPO", "city": "Nagpur", "state_code": "MH"},
        ]
        response = self.admin.post(f"{API}/admin/catalog/pincodes/bulk-insert/", {"rows": rows}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("Add it first", str(response.data["errors"]["rows"][0]["errors"]["city"]))
        response = self.admin.post(f"{API}/admin/catalog/pincodes/bulk-insert/", {"rows": rows[:1]}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertTrue(Pincode.objects.filter(code="411001", city=self.pune).exists())

    def test_bad_pincode_in_bulk(self):
        rows = [{"pincode": "41100", "city": "Pune", "state_code": "MH"}]
        response = self.admin.post(f"{API}/admin/catalog/pincodes/bulk-insert/", {"rows": rows}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("pincode", response.data["errors"]["rows"][0]["errors"])

    def test_empty_rows_refused(self):
        response = self.admin.post(f"{API}/admin/catalog/states/bulk-insert/", {"rows": []}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_csv_upload_states_cities_pincodes(self):
        states = "Name,Code,GST_Code,is_active\nKarnataka,KA,29,true\n\n"
        response = self.admin.post(
            f"{API}/admin/catalog/states/csv-upload/", {"file": csv_file(states)}, format="multipart"
        )
        self.assertEqual(response.status_code, 201, response.data)
        cities = "name,state_code\nBengaluru,KA\nMysuru,KA\n"
        response = self.admin.post(
            f"{API}/admin/catalog/cities/csv-upload/", {"file": csv_file(cities)}, format="multipart"
        )
        self.assertEqual(response.data["created"], 2)
        pincodes = "pincode,area_name,city,state_code\n560001,Bengaluru GPO,Bengaluru,KA\n570001,Mysuru HO,Mysuru,KA\n"
        response = self.admin.post(
            f"{API}/admin/catalog/pincodes/csv-upload/", {"file": csv_file(pincodes)}, format="multipart"
        )
        self.assertEqual(response.data["created"], 2)
        lookup = self.anon.post(f"{API}/catalog/pincodes/lookup/", {"pincode": "560001"}, format="json")
        self.assertEqual(lookup.data["results"][0]["state_code"], "KA")
        self.assertEqual(AuditLog.objects.get(action="pincodes.bulk").after["source"], "csv")

    def test_csv_dry_run_and_bad_file(self):
        response = self.admin.post(
            f"{API}/admin/catalog/cities/csv-upload/",
            {"file": csv_file("name,state_code\nNagpur,MH\n"), "dry_run": "true"}, format="multipart",
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(City.objects.filter(name="Nagpur").exists())
        bad = SimpleUploadedFile("bad.csv", "name\nPuné\n".encode("latin-1"), content_type="text/csv")
        response = self.admin.post(f"{API}/admin/catalog/cities/csv-upload/", {"file": bad}, format="multipart")
        self.assertEqual(response.status_code, 400)
        self.assertIn("file", response.data["errors"])

    def test_csv_samples(self):
        expected = {
            "states": "name,code,gst_code,is_active",
            "cities": "name,state_code,is_active",
            "pincodes": "pincode,area_name,city,state_code,is_active",
        }
        for kind, header in expected.items():
            response = self.admin.get(f"{API}/admin/catalog/{kind}/csv-sample/")
            self.assertEqual(response.status_code, 200, kind)
            self.assertIn("text/csv", response["Content-Type"])
            lines = csv_text(response).strip().splitlines()
            self.assertEqual(lines[0].strip(), header)
            self.assertEqual(len(lines), 3)

    def test_sample_file_uploads_cleanly(self):
        """Admin downloads a sample, fills it in and uploads it unchanged: it works."""
        for kind in ("states", "cities", "pincodes"):
            text = csv_text(self.admin.get(f"{API}/admin/catalog/{kind}/csv-sample/"))
            response = self.admin.post(
                f"{API}/admin/catalog/{kind}/csv-upload/", {"file": csv_file(text)}, format="multipart"
            )
            self.assertIn(response.status_code, (200, 201), (kind, response.data))


# ===========================================================================
# 4. Event request venue
# ===========================================================================

class VenueTests(BaseTest):
    def create(self, **extra):
        body = {"event_type_id": self.marriage.id, "event_date": future(), "city_id": self.pune.id,
                "venue": "Royal Lawns", **extra}
        return self.customer.post(f"{API}/customer/requests/create/", body, format="json")

    def test_venue_address_landmark_and_pincode_saved(self):
        response = self.create(venue_address="Baner Road", landmark="Near the temple", venue_pincode="411045")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["venue_address"], "Baner Road")
        self.assertEqual(response.data["landmark"], "Near the temple")
        self.assertEqual(response.data["venue_pincode"], "411045")
        self.assertEqual(response.data["city"]["state_code"], "MH")

    def test_pincode_of_another_city_is_refused(self):
        response = self.create(venue_pincode="400001")  # Mumbai pincode, Pune event
        self.assertEqual(response.status_code, 400)
        self.assertIn("Mumbai", str(response.data["errors"]["venue_pincode"]))

    def test_unknown_pincode_is_allowed_unless_strict(self):
        self.assertEqual(self.create(venue_pincode="411001").status_code, 201)
        with override_settings(PINCODE_STRICT=True):
            response = self.create(venue_pincode="411002")
        self.assertEqual(response.status_code, 400)

    def test_bad_pincode_format(self):
        response = self.create(venue_pincode="4110")
        self.assertEqual(response.status_code, 400)
        self.assertIn("venue_pincode", response.data["errors"])

    def test_changing_city_rechecks_saved_pincode(self):
        request_id = self.create(venue_pincode="411045").data["id"]
        response = self.customer.post(
            f"{API}/customer/requests/update/", {"id": request_id, "city_id": self.mumbai.id}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("venue_pincode", response.data["errors"])
        response = self.customer.post(
            f"{API}/customer/requests/update/",
            {"id": request_id, "city_id": self.mumbai.id, "venue_pincode": "400001"}, format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)

    def test_submit_needs_venue_pincode(self):
        request_id = self.create().data["id"]
        self.customer.post(
            f"{API}/customer/requests/items/add/", {"request_id": request_id, "category_id": self.photography.id},
            format="json",
        )
        response = self.customer.post(f"{API}/customer/requests/submit/", {"id": request_id}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("venue_pincode", response.data["errors"])
        self.customer.post(
            f"{API}/customer/requests/update/", {"id": request_id, "venue_pincode": "411045"}, format="json"
        )
        response = self.customer.post(f"{API}/customer/requests/submit/", {"id": request_id}, format="json")
        self.assertEqual(response.status_code, 200, response.data)

    def test_admin_updates_venue(self):
        request_id = self.create(venue_pincode="411045").data["id"]
        EventRequest.objects.filter(pk=request_id).update(status=Status.SUBMITTED)
        bad = self.admin.post(
            f"{API}/admin/requests/update/", {"id": request_id, "venue_pincode": "400001", "note": "fix"}, format="json"
        )
        self.assertEqual(bad.status_code, 400)
        ok = self.admin.post(
            f"{API}/admin/requests/update/",
            {"id": request_id, "venue_address": "Pashan Road", "landmark": "Lake", "note": "Customer called"},
            format="json",
        )
        self.assertEqual(ok.status_code, 200, ok.data)
        self.assertEqual(ok.data["venue_address"], "Pashan Road")

    def test_supplier_sees_full_address_only_after_connect(self):
        supplier_user, supplier = make_supplier("photo@test.com", "Shree Photo", self.pune)
        listing = make_listing(supplier, self.photography, [self.pune], "Wedding Photos")
        request_id = self.create(venue_address="Baner Road", landmark="Temple", venue_pincode="411045").data["id"]
        event_request = EventRequest.objects.get(pk=request_id)
        event_request.status = Status.SUPPLIERS_CONTACTED
        event_request.save()
        item = event_request.items.create(category=self.photography)
        lead = Lead.objects.create(
            request_item=item, supplier=supplier, listing=listing, status=Lead.Status.QUOTED,
            quoted_price=Decimal("20000"), expires_at=timezone.now() + timedelta(hours=48),
        )
        supplier_client = client_for(supplier_user)
        detail = supplier_client.post(f"{API}/supplier/leads/detail/", {"id": lead.id}, format="json").data
        self.assertEqual(detail["venue_pincode"], "411045")
        self.assertEqual(detail["state"], "Maharashtra")
        self.assertNotIn("venue_address", detail)
        self.assertIsNone(detail["connection"])

        Connection.objects.create(request=event_request, request_item=item, supplier=supplier, lead=lead,
                                  connected_by=self.admin_user)
        detail = supplier_client.post(f"{API}/supplier/leads/detail/", {"id": lead.id}, format="json").data
        self.assertEqual(detail["connection"]["venue_address"], "Baner Road")
        self.assertEqual(detail["connection"]["landmark"], "Temple")


# ===========================================================================
# 5. Profiles
# ===========================================================================

class ProfileTests(BaseTest):
    def test_customer_profile_city_and_pincode(self):
        response = self.customer.patch(
            f"{API}/customer/profile/", {"city_id": self.pune.id, "pincode": "411045", "address": "Flat 4"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual((response.data["city"], response.data["state"], response.data["state_code"]),
                         ("Pune", "Maharashtra", "MH"))
        # A lone pincode is checked against the saved city.
        bad = self.customer.patch(f"{API}/customer/profile/", {"pincode": "400001"}, format="json")
        self.assertEqual(bad.status_code, 400)
        # The customer may clear the city.
        cleared = self.customer.patch(f"{API}/customer/profile/", {"city_id": None, "pincode": ""}, format="json")
        self.assertEqual(cleared.status_code, 200, cleared.data)
        self.assertEqual(cleared.data["city"], "")
        self.assertIsNone(cleared.data["city_id"])

    def test_supplier_profile_needs_city_and_pincode(self):
        api = client_for(make_user("new@test.com", role=User.Role.SUPPLIER))
        response = api.post(f"{API}/supplier/profile/", {"business_name": "Sur Band"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("city_id", response.data["errors"])
        self.assertIn("pincode", response.data["errors"])
        wrong = api.post(
            f"{API}/supplier/profile/",
            {"business_name": "Sur Band", "city_id": self.pune.id, "pincode": "400001"}, format="json",
        )
        self.assertEqual(wrong.status_code, 400)
        ok = api.post(
            f"{API}/supplier/profile/",
            {"business_name": "Sur Band", "city_id": self.pune.id, "pincode": "411045"}, format="json",
        )
        self.assertEqual(ok.status_code, 201, ok.data)
        self.assertEqual(ok.data["state_id"], self.mh.id)

    def test_inactive_city_refused(self):
        self.pune.is_active = False
        self.pune.save()
        response = self.customer.patch(f"{API}/customer/profile/", {"city_id": self.pune.id}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("city_id", response.data["errors"])

    def test_admin_supplier_search_by_state_and_city(self):
        make_supplier("pune@test.com", "Pune Studio", self.pune, with_plan=False)
        make_supplier("goa@test.com", "Goa Studio", self.panaji, with_plan=False)
        by_state = self.admin.post(f"{API}/admin/suppliers/search/", {"state_id": self.ga.id}, format="json")
        self.assertEqual([row["business_name"] for row in by_state.data["results"]], ["Goa Studio"])
        self.assertEqual(by_state.data["results"][0]["state"], "Goa")
        by_city = self.admin.post(f"{API}/admin/suppliers/search/", {"city_id": self.pune.id}, format="json")
        self.assertEqual(by_city.data["count"], 1)


# ===========================================================================
# 6. Site-wide location filter
# ===========================================================================

class LocationFilterTests(BaseTest):
    def setUp(self):
        super().setUp()
        _, pune_supplier = make_supplier("pune@test.com", "Pune Studio", self.pune)
        _, goa_supplier = make_supplier("goa@test.com", "Goa Studio", self.panaji)
        self.pune_photo = make_listing(pune_supplier, self.photography, [self.pune], "Pune Photos")
        self.pune_food = make_listing(pune_supplier, self.catering, [self.pune, self.mumbai], "Pune Food")
        self.mumbai_photo = make_listing(goa_supplier, self.photography, [self.mumbai], "Mumbai Photos")
        self.goa_photo = make_listing(goa_supplier, self.photography, [self.panaji], "Goa Photos")

    def titles(self, response):
        return sorted(row["title"] for row in response.data["results"])

    def test_browse_listings_by_city_and_state(self):
        url = f"{API}/browse/listings/search/"
        by_city = self.anon.post(url, {"city_id": self.pune.id}, format="json")
        self.assertEqual(self.titles(by_city), ["Pune Food", "Pune Photos"])
        by_state = self.anon.post(url, {"state_id": self.mh.id}, format="json")
        self.assertEqual(by_state.data["count"], 3)  # Pune Food serves 2 MH cities but is counted once
        by_goa = self.anon.post(url, {"state_id": self.ga.id, "category_id": self.photography.id}, format="json")
        self.assertEqual(self.titles(by_goa), ["Goa Photos"])

    def test_city_must_be_in_the_state(self):
        response = self.anon.post(
            f"{API}/browse/listings/search/", {"state_id": self.ga.id, "city_id": self.pune.id}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("city_id", response.data["errors"])

    def test_browse_categories_counts_by_location(self):
        everywhere = {row["name"]: row["listing_count"] for row in self.anon.get(f"{API}/browse/categories/").data}
        self.assertEqual(everywhere, {"Photography": 3, "Catering": 1})
        goa = self.anon.post(f"{API}/browse/categories/", {"state_id": self.ga.id}, format="json")
        self.assertEqual(goa.status_code, 200)
        self.assertEqual({row["name"]: row["listing_count"] for row in goa.data}, {"Photography": 1, "Catering": 0})
        mumbai = self.anon.post(f"{API}/browse/categories/", {"city_id": self.mumbai.id}, format="json")
        self.assertEqual({row["name"]: row["listing_count"] for row in mumbai.data}, {"Photography": 1, "Catering": 1})

    def test_listing_detail_similar_follows_location(self):
        url = f"{API}/browse/listings/detail/"
        everywhere = self.anon.post(url, {"id": self.pune_photo.id}, format="json")
        self.assertEqual(everywhere.status_code, 200)
        self.assertEqual(sorted(row["title"] for row in everywhere.data["similar"]), ["Goa Photos", "Mumbai Photos"])
        in_mumbai = self.anon.post(url, {"id": self.pune_photo.id, "city_id": self.mumbai.id}, format="json")
        self.assertEqual([row["title"] for row in in_mumbai.data["similar"]], ["Mumbai Photos"])
        self.assertEqual(in_mumbai.data["supplier"]["state"], "Maharashtra")
        self.assertEqual(in_mumbai.data["cities"][0]["state_code"], "MH")

    def test_admin_listing_search_by_state(self):
        response = self.admin.post(f"{API}/admin/listings/search/", {"state_id": self.mh.id}, format="json")
        self.assertEqual(response.data["count"], 3)

    def test_requests_and_leads_by_location(self):
        for city in (self.pune, self.panaji):
            EventRequest.objects.create(customer=self.customer_user, event_type=self.marriage, city=city,
                                        event_date=timezone.localdate() + timedelta(days=20),
                                        status=Status.SUBMITTED, venue_pincode="411045")
        mine = self.customer.post(f"{API}/customer/requests/search/", {"state_id": self.ga.id}, format="json")
        self.assertEqual(mine.data["count"], 1)
        admin = self.admin.post(f"{API}/admin/requests/search/", {"state_id": self.mh.id}, format="json")
        self.assertEqual(admin.data["count"], 1)
        admin = self.admin.post(f"{API}/admin/requests/search/", {"city_id": self.panaji.id}, format="json")
        self.assertEqual(admin.data["results"][0]["city"]["name"], "Panaji")

        supplier_user, supplier = make_supplier("leads@test.com", "Lead Studio", self.pune)
        for event_request in EventRequest.objects.all():
            item = event_request.items.create(category=self.photography)
            Lead.objects.create(request_item=item, supplier=supplier, expires_at=timezone.now() + timedelta(hours=48))
        leads = client_for(supplier_user).post(f"{API}/supplier/leads/search/", {"city_id": self.pune.id}, format="json")
        self.assertEqual(leads.data["count"], 1)
        self.assertEqual(leads.data["results"][0]["state"], "Maharashtra")


# ===========================================================================
# 7. Invoice, export, seed
# ===========================================================================

class OtherPlacesTests(BaseTest):
    def test_invoice_shows_supplier_state_and_gst_code(self):
        _, supplier = make_supplier("inv@test.com", "Invoice Studio", self.pune)
        plan = SubscriptionPlan.objects.create(name="Gold", duration_months=1, price=Decimal("499.00"))
        order = PaymentOrder.objects.create(
            supplier=supplier, plan=plan, razorpay_order_id="order_test_1", plan_name="Gold", duration_months=1, amount=Decimal("499.00"),
            status=PaymentOrder.Status.PAID, paid_at=timezone.now(), invoice_number="INV-1",
        )
        buyer = invoice_data(order)["buyer"]
        self.assertEqual((buyer["city"], buyer["state"], buyer["state_code"], buyer["pincode"]),
                         ("Pune", "Maharashtra", "27", "411045"))

    def test_supplier_export_has_state_and_pincode(self):
        make_supplier("exp@test.com", "Export Studio", self.pune, with_plan=False)
        response = self.admin.post(f"{API}/admin/exports/suppliers/", {}, format="json")
        self.assertEqual(response.status_code, 200)
        text = csv_text(response)
        self.assertIn("state,pincode", text.splitlines()[0])
        self.assertIn("Pune,Maharashtra,411045", text)

    def test_seed_loads_all_states_once(self):
        call_command("seed_catalog", stdout=StringIO())
        call_command("seed_catalog", stdout=StringIO())
        self.assertEqual(State.objects.count(), 36)  # MH and GA already existed and were kept
        self.assertEqual(State.objects.get(code="KA").gst_code, "29")
        self.assertEqual(City.objects.get(name="Nagpur").state, self.mh)


# ===========================================================================
# 8. URL rules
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
    "catalog/states/", "catalog/cities/search/", "catalog/pincodes/lookup/",
    *[f"admin/catalog/states/{action}" for action in
      ("", "create/", "detail/", "update/", "delete/", "bulk-insert/", "csv-upload/", "csv-sample/")],
    *[f"admin/catalog/cities/{action}/" for action in ("search", "bulk-insert", "csv-upload", "csv-sample")],
    *[f"admin/catalog/pincodes/{action}/" for action in
      ("search", "create", "detail", "update", "delete", "bulk-insert", "csv-upload", "csv-sample")],
]


class UrlRuleTests(TestCase):
    def test_all_23_new_urls_exist_with_the_right_role(self):
        self.assertEqual(len(NEW_URLS), 23)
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

    def test_public_location_apis_need_no_login(self):
        self.assertEqual(APIClient().get(f"{API}/catalog/states/").status_code, 200)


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
    print(f"BATCH 7 RESULT: {result.testsRun - failed}/{result.testsRun} passed")
    print("ALL TESTS PASSED" if failed == 0 else f"{failed} TEST(S) FAILED - paste this output back")
    print("=" * 60)
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    run()
