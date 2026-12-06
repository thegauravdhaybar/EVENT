"""
Batch 8 tests:
  1. load_pincodes: India Post directory -> states, districts (cities), pincodes
     (old state spellings, office suffixes, existing cities reused, safe to re-run,
      dry run, bad rows skipped, download with the data.gov.in API)
  2. seed_demo: demo logins + data, after existing users, safe to re-run,
     --clear removes only demo data, refuses to run with DEBUG off

Run from the project folder (where manage.py is):

    python scripts/test_batch_8.py

To run every batch one after another:   python scripts/test_all.py
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from io import StringIO
from unittest import mock
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.core.cache import cache  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.core.management.base import CommandError  # noqa: E402
from django.test import TestCase, override_settings  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from accounts.models import SupplierProfile, User  # noqa: E402
from event_requests.models import Connection, EventRequest, Lead  # noqa: E402
from locations import india_post  # noqa: E402
from locations.models import City, Pincode, State  # noqa: E402
from listings.models import Listing  # noqa: E402
from reviews.models import Review  # noqa: E402
from support.models import Ticket  # noqa: E402

API = "/api/v1"
TEMP_DIR = tempfile.mkdtemp(prefix="event_test_batch8_")

HEADER = "circlename,regionname,divisionname,officename,pincode,officetype,delivery,district,statename\n"
DIRECTORY = HEADER + "\n".join([
    "MH Circle,Pune,Pune East,Baner S.O,411045,PO,Delivery,PUNE,MAHARASHTRA",
    "MH Circle,Pune,Pune GPO,Pune G.P.O.,411001,HO,Delivery,PUNE,MAHARASHTRA",
    "MH Circle,Pune,Pune GPO,Pune G.P.O.,411001,HO,Delivery,PUNE,MAHARASHTRA",
    "MH Circle,Pune,Pune West,Kothrud S.O,411038,PO,Delivery,PUNE,MAHARASHTRA",
    "TN Circle,Chennai,Chennai City,Anna Nagar H.O,600040,HO,Delivery,CHENNAI,TAMIL NADU",
    "CG Circle,Raipur,Raipur,Raipur H.O,492001,HO,Delivery,RAIPUR,CHATTISGARH",
    "OD Circle,x,x,Puri B.O,752001,BO,Delivery,PURI,ORISSA",
    "x,x,x,Silvassa S.O,396230,SO,Delivery,DADRA & NAGAR HAVELI,THE DADRA AND NAGAR HAVELI AND DAMAN AND DIU",
    "x,x,x,Port Blair H.O,744101,HO,Delivery,SOUTH ANDAMAN,ANDAMAN & NICOBAR ISLANDS",
    "x,x,x,Bad Office,12345,BO,Delivery,X,MAHARASHTRA",
    "x,x,x,Nowhere BO,999999,BO,Delivery,X,ATLANTIS",
]) + "\n"


def write_file(text, name="directory.csv", encoding="utf-8-sig"):
    path = os.path.join(TEMP_DIR, name)
    with open(path, "w", encoding=encoding, newline="") as handle:
        handle.write(text)
    return path


def run_command(*args, **options):
    out = StringIO()
    call_command(*args, stdout=out, **options)
    return out.getvalue()


# ===========================================================================
# 1. load_pincodes
# ===========================================================================

class LoadPincodesTests(TestCase):
    def setUp(self):
        self.mh = State.objects.create(name="Maharashtra", code="MH", gst_code="27")
        self.pune = City.objects.create(name="Pune", state=self.mh)  # e.g. from seed_catalog
        self.path = write_file(DIRECTORY)

    def test_loads_states_districts_and_pincodes(self):
        output = run_command("load_pincodes", file=[self.path])
        self.assertIn("5 cities", output)
        self.assertIn("8 pincodes", output)
        self.assertEqual(State.objects.count(), 36)  # all states exist afterwards
        self.assertEqual(City.objects.filter(name="Pune").count(), 1)  # existing city reused
        self.assertEqual(
            set(Pincode.objects.filter(city=self.pune).values_list("code", "area_name")),
            {("411045", "Baner"), ("411001", "Pune G.P.O."), ("411038", "Kothrud")},
        )

    def test_old_state_spellings_are_matched(self):
        run_command("load_pincodes", file=[self.path])
        expected = {
            "492001": "Chhattisgarh", "752001": "Odisha", "600040": "Tamil Nadu",
            "396230": "Dadra and Nagar Haveli and Daman and Diu", "744101": "Andaman and Nicobar Islands",
        }
        for code, state in expected.items():
            pincode = Pincode.objects.select_related("city__state").get(code=code)
            self.assertEqual(pincode.city.state.name, state, code)
        self.assertEqual(Pincode.objects.get(code="744101").city.name, "South Andaman")

    def test_bad_rows_are_skipped_and_reported(self):
        output = run_command("load_pincodes", file=[self.path])
        self.assertIn("bad pincode 1", output)
        self.assertIn("ATLANTIS", output)
        self.assertFalse(Pincode.objects.filter(code__in=["12345", "999999"]).exists())

    def test_safe_to_run_again(self):
        run_command("load_pincodes", file=[self.path])
        counts = (City.objects.count(), Pincode.objects.count())
        output = run_command("load_pincodes", file=[self.path])
        self.assertIn("Added: 0 cities (districts), 0 pincodes", output)
        self.assertEqual((City.objects.count(), Pincode.objects.count()), counts)

    def test_existing_data_is_kept(self):
        Pincode.objects.create(code="411045", city=self.pune, area_name="Baner", is_active=False)
        run_command("load_pincodes", file=[self.path])
        self.assertFalse(Pincode.objects.get(code="411045").is_active)  # admin's change kept

    def test_dry_run_saves_nothing(self):
        output = run_command("load_pincodes", file=[self.path], dry_run=True)
        self.assertIn("DRY RUN", output)
        self.assertEqual(Pincode.objects.count(), 0)
        self.assertEqual(State.objects.count(), 1)

    def test_windows_encoded_file(self):
        path = write_file(HEADER + "x,x,x,Mahim S.O,400016,SO,Delivery,MUMBAI,MAHARASHTRA\n",
                          name="cp1252.csv", encoding="cp1252")
        run_command("load_pincodes", file=[path])
        self.assertTrue(Pincode.objects.filter(code="400016", city__name="Mumbai").exists())

    def test_lookup_api_works_after_loading(self):
        run_command("load_pincodes", file=[self.path])
        response = APIClient(SERVER_NAME="localhost").post(
            f"{API}/catalog/pincodes/lookup/", {"pincode": "600040"}, format="json"
        )
        self.assertTrue(response.data["found"])
        self.assertEqual(response.data["results"][0]["city"], "Chennai")

    def test_no_input_is_an_error(self):
        with self.assertRaises(CommandError):
            run_command("load_pincodes")
        with self.assertRaises(CommandError):
            run_command("load_pincodes", file=["/no/such/file.csv"])

    def test_fetch_needs_an_api_key(self):
        with mock.patch.dict(os.environ, {"DATA_GOV_IN_API_KEY": ""}):
            with self.assertRaises(CommandError):
                run_command("load_pincodes", fetch=True)

    def test_fetch_pages_through_the_api(self):
        records = [
            {"officename": "Baner S.O", "pincode": 411045, "district": "PUNE", "statename": "MAHARASHTRA"},
            {"officename": "Anna Nagar H.O", "pincode": "600040", "district": "CHENNAI", "statename": "TAMIL NADU"},
            {"officename": "Raipur H.O", "pincode": "492001", "district": "RAIPUR", "statename": "CHHATTISGARH"},
        ]
        urls = []

        class FakeResponse(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def opener(url, timeout):
            urls.append(url)
            offset = int(url.split("offset=")[1].split("&")[0])
            page = records[offset:offset + 2]
            return FakeResponse(json.dumps({"total": len(records), "records": page}).encode())

        rows = india_post.fetch_rows("my-key", page_size=2, log=lambda text: None, opener=opener)
        self.assertEqual(len(rows), 3)
        self.assertEqual(len(urls), 2)
        self.assertIn("api-key=my-key", urls[0])
        summary = india_post.import_rows(rows)
        self.assertEqual(summary["pincodes_created"], 3)


# ===========================================================================
# 2. seed_demo
# ===========================================================================

@override_settings(DEBUG=True)
class SeedDemoTests(TestCase):
    def setUp(self):
        cache.clear()
        # The person's database already has 3 users.
        self.existing = [
            User.objects.create_user(email=f"real{number}@test.com", password="Str0ng!Passw0rd")
            for number in range(1, 4)
        ]

    def login(self, email):
        client = APIClient(SERVER_NAME="localhost")
        response = client.post(f"{API}/auth/login/", {"email": email, "password": "Demo@12345"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
        return client

    def test_creates_logins_and_data_after_existing_users(self):
        output = run_command("seed_demo")
        self.assertIn("supplier1@demo.com", output)
        demo = User.objects.filter(email__endswith="@demo.com")
        self.assertEqual(demo.count(), 11)
        self.assertGreater(min(demo.values_list("id", flat=True)), max(user.id for user in self.existing))
        self.assertEqual(User.objects.get(email="admin@demo.com").role, User.Role.ADMIN)
        self.assertEqual(SupplierProfile.objects.filter(approval_status="PENDING").count(), 1)
        self.assertEqual(Listing.objects.filter(status=Listing.Status.APPROVED).count(), 8)
        self.assertEqual(
            set(EventRequest.objects.values_list("status", flat=True)),
            {"DRAFT", "CANCELLED", "SUBMITTED", "SUPPLIERS_CONTACTED", "CONFIRMED", "COMPLETED"},
        )
        self.assertEqual(Lead.objects.count(), 5)
        self.assertEqual(Connection.objects.count(), 3)
        self.assertEqual(Review.objects.count(), 1)
        self.assertEqual(Ticket.objects.count(), 2)

    def test_demo_logins_work_in_the_apps(self):
        run_command("seed_demo")
        browse = APIClient(SERVER_NAME="localhost").post(f"{API}/browse/listings/search/", {}, format="json")
        self.assertEqual(browse.data["count"], 8)  # live: approved supplier + running plan
        customer = self.login("customer3@demo.com")
        mine = customer.post(f"{API}/customer/requests/search/", {}, format="json")
        self.assertEqual(mine.data["count"], 1)
        admin = self.login("admin@demo.com")
        self.assertEqual(admin.get(f"{API}/admin/dashboard/").status_code, 200)
        self.assertEqual(admin.post(f"{API}/admin/requests/search/", {}, format="json").data["count"], 5)
        supplier = self.login("supplier1@demo.com")
        self.assertEqual(supplier.get(f"{API}/supplier/dashboard/").status_code, 200)
        reviews = supplier.post(f"{API}/supplier/reviews/search/", {}, format="json")
        self.assertEqual(reviews.data["summary"]["count"], 1)

    def test_safe_to_run_again(self):
        run_command("seed_demo")
        output = run_command("seed_demo")
        self.assertIn("already there", output)
        self.assertEqual(User.objects.filter(email__endswith="@demo.com").count(), 11)

    def test_clear_removes_only_demo_data(self):
        run_command("seed_demo")
        run_command("seed_demo", clear=True)
        self.assertEqual(User.objects.count(), 3)
        self.assertEqual(EventRequest.objects.count(), 0)
        self.assertEqual(Listing.objects.count(), 0)
        self.assertTrue(State.objects.exists())  # catalog stays

    def test_reset_makes_a_fresh_copy(self):
        run_command("seed_demo")
        run_command("seed_demo", reset=True)
        self.assertEqual(User.objects.filter(email__endswith="@demo.com").count(), 11)
        self.assertEqual(User.objects.count(), 14)

    @override_settings(DEBUG=False)
    def test_refuses_on_the_live_server(self):
        with self.assertRaises(CommandError):
            run_command("seed_demo")
        with self.assertRaises(CommandError):
            run_command("seed_demo", clear=True)
        self.assertFalse(User.objects.filter(email__endswith="@demo.com").exists())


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
        shutil.rmtree(TEMP_DIR, ignore_errors=True)

    failed = len(result.failures) + len(result.errors)
    print("\n" + "=" * 60)
    print(f"BATCH 8 RESULT: {result.testsRun - failed}/{result.testsRun} passed")
    print("ALL TESTS PASSED" if failed == 0 else f"{failed} TEST(S) FAILED - paste this output back")
    print("=" * 60)
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    run()
