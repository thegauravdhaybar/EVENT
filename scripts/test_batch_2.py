"""
Batch 2 tests: subscriptions, listings (photos and videos), admin listing
approval, customer browse.

Run from the project folder (where manage.py is):

    python scripts/test_batch_2.py

It creates a separate MySQL test database (test_<DB_NAME>), runs every test,
deletes the test database and prints a summary. Your real data is not touched.
Uploaded files go to a temporary folder, so no AWS account is needed.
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
from django.utils import timezone  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from accounts.models import SupplierProfile, User  # noqa: E402
from adminpanel.models import AuditLog  # noqa: E402
from events.models import Category, EventType  # noqa: E402
from locations.models import City, State  # noqa: E402
from listings.models import Listing, ListingMedia  # noqa: E402
from subscriptions.models import SubscriptionPlan, SupplierSubscription  # noqa: E402
from subscriptions.services import activate_subscription  # noqa: E402

PASSWORD = "Str0ng!Passw0rd"
API = "/api/v1"

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 32
MP4_BYTES = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32
EXE_BYTES = b"MZ\x90\x00" + b"\x00" * 32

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
    profile = SupplierProfile.objects.create(
        user=user, business_name=name, approval_status=status
    )
    return user, profile


def make_plan(name="Basic", months=1, price="499.00", limit=2):
    return SubscriptionPlan.objects.create(
        name=name, duration_months=months, price=Decimal(price), max_active_listings=limit
    )


def give_plan(profile, plan=None):
    return activate_subscription(
        supplier=profile, plan=plan or make_plan(name=f"Plan for {profile.id}"),
        source=SupplierSubscription.Source.MANUAL,
    )


def client_for(user):
    client = APIClient()
    response = client.post(f"{API}/auth/login/", {"email": user.email, "password": PASSWORD}, format="json")
    assert response.status_code == 200, response.data
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
    return client


def image(content=PNG_BYTES, name="photo.png"):
    return SimpleUploadedFile(name, content, content_type="image/png")


@override_settings(STORAGES=LOCAL_STORAGE, MEDIA_ROOT=TEST_MEDIA_ROOT)
class BaseTest(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.photography = Category.objects.create(name="Photography")
        self.band = Category.objects.create(name="Band")
        self.marriage = EventType.objects.create(name="Marriage")
        self.pune = City.objects.create(name="Pune", state=get_state())
        self.mumbai = City.objects.create(name="Mumbai", state=get_state())

    def create_listing(self, api, **overrides):
        body = {
            "category_id": self.photography.id,
            "title": "Wedding Photography",
            "description": "Candid and traditional",
            "price": "25000.00",
            "price_unit": "PER_EVENT",
            "event_type_ids": [self.marriage.id],
            "city_ids": [self.pune.id],
        }
        body.update(overrides)
        response = api.post(f"{API}/supplier/listings/create/", body, format="json")
        assert response.status_code == 201, response.data
        return response.data

    def upload(self, api, listing_id, file=None):
        return api.post(
            f"{API}/supplier/listings/media/upload/",
            {"listing_id": listing_id, "file": file or image()},
            format="multipart",
        )

    def make_live_listing(self, supplier_api, admin_api, **overrides):
        """Create, add a photo, submit and approve. Returns the listing id."""
        listing = self.create_listing(supplier_api, **overrides)
        self.upload(supplier_api, listing["id"])
        submit = supplier_api.post(f"{API}/supplier/listings/submit/", {"id": listing["id"]}, format="json")
        assert submit.status_code == 200, submit.data
        approve = admin_api.post(f"{API}/admin/listings/approve/", {"id": listing["id"]}, format="json")
        assert approve.status_code == 200, approve.data
        return listing["id"]


# ===========================================================================
# 1. Plans
# ===========================================================================

class PlanTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.admin = client_for(make_admin())
        self.supplier_user, self.profile = make_supplier()
        self.supplier = client_for(self.supplier_user)

    def test_admin_creates_updates_and_lists_plans(self):
        body = {"name": "Gold", "duration_months": 3, "price": "1299.00", "max_active_listings": 10}
        created = self.admin.post(f"{API}/admin/subscriptions/plans/create/", body, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["price"], "1299.00")

        updated = self.admin.post(
            f"{API}/admin/subscriptions/plans/update/", {"id": created.data["id"], "price": "999.00"}, format="json"
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.data["price"], "999.00")
        self.assertEqual(len(self.admin.get(f"{API}/admin/subscriptions/plans/").data), 1)
        self.assertTrue(AuditLog.objects.filter(action="plan.update").exists())

    def test_plan_rules(self):
        make_plan(name="Gold")
        duplicate = self.admin.post(
            f"{API}/admin/subscriptions/plans/create/",
            {"name": "gold", "duration_months": 1, "price": "1", "max_active_listings": 1},
            format="json",
        )
        self.assertEqual(duplicate.status_code, 400)
        bad_duration = self.admin.post(
            f"{API}/admin/subscriptions/plans/create/",
            {"name": "Odd", "duration_months": 5, "price": "1", "max_active_listings": 1},
            format="json",
        )
        self.assertEqual(bad_duration.status_code, 400)
        self.assertIn("duration_months", bad_duration.data["errors"])

    def test_supplier_sees_only_active_plans(self):
        make_plan(name="Visible")
        hidden = make_plan(name="Hidden")
        hidden.is_active = False
        hidden.save()
        response = self.supplier.get(f"{API}/subscriptions/plans/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([plan["name"] for plan in response.data], ["Visible"])

    def test_customer_cannot_see_plans(self):
        customer = client_for(make_user("c@test.com"))
        self.assertEqual(customer.get(f"{API}/subscriptions/plans/").status_code, 403)

    def test_bought_plan_cannot_be_deleted(self):
        unused = make_plan(name="Unused")
        used = make_plan(name="Used")
        give_plan(self.profile, used)
        ok = self.admin.post(f"{API}/admin/subscriptions/plans/delete/", {"id": unused.id}, format="json")
        self.assertEqual(ok.status_code, 200)
        blocked = self.admin.post(f"{API}/admin/subscriptions/plans/delete/", {"id": used.id}, format="json")
        self.assertEqual(blocked.status_code, 409)


# ===========================================================================
# 2. Supplier subscriptions
# ===========================================================================

class SubscriptionTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.admin = client_for(make_admin())
        self.supplier_user, self.profile = make_supplier()
        self.supplier = client_for(self.supplier_user)
        self.plan = make_plan(name="Quarterly", months=3, limit=5)

    def activate(self, supplier_id=None, plan_id=None):
        return self.admin.post(
            f"{API}/admin/subscriptions/activate/",
            {"supplier_id": supplier_id or self.profile.id, "plan_id": plan_id or self.plan.id, "note": "Cash"},
            format="json",
        )

    def test_no_plan_yet(self):
        response = self.supplier.get(f"{API}/supplier/subscription/")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["has_active_plan"])
        self.assertEqual(response.data["listings_limit"], 0)

    def test_admin_activates_plan_for_offline_payment(self):
        response = self.activate()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["status"], "ACTIVE")
        self.assertEqual(response.data["source"], "MANUAL")

        mine = self.supplier.get(f"{API}/supplier/subscription/").data
        self.assertTrue(mine["has_active_plan"])
        self.assertEqual(mine["listings_limit"], 5)
        self.assertGreaterEqual(mine["days_left"], 88)
        self.assertTrue(AuditLog.objects.filter(action="subscription.activate").exists())

    def test_cannot_activate_for_unapproved_supplier(self):
        _, pending = make_supplier("p@test.com", status=SupplierProfile.ApprovalStatus.PENDING)
        self.assertEqual(self.activate(supplier_id=pending.id).status_code, 409)

    def test_renewal_starts_after_current_plan_ends(self):
        first = SupplierSubscription.objects.get(pk=self.activate().data["id"])
        second = SupplierSubscription.objects.get(pk=self.activate().data["id"])
        self.assertEqual(second.starts_at, first.expires_at)

        mine = self.supplier.get(f"{API}/supplier/subscription/").data
        self.assertEqual(mine["current"]["id"], first.id)
        self.assertEqual([item["id"] for item in mine["upcoming"]], [second.id])
        history = self.supplier.get(f"{API}/supplier/subscription/history/").data
        self.assertEqual(len(history), 2)

    def test_extend_and_cancel(self):
        subscription_id = self.activate().data["id"]
        before = SupplierSubscription.objects.get(pk=subscription_id).expires_at

        extend = self.admin.post(
            f"{API}/admin/subscriptions/extend/", {"id": subscription_id, "days": 10, "reason": "Goodwill"},
            format="json",
        )
        self.assertEqual(extend.status_code, 200, extend.data)
        after = SupplierSubscription.objects.get(pk=subscription_id).expires_at
        self.assertEqual(after - before, timedelta(days=10))

        cancel = self.admin.post(
            f"{API}/admin/subscriptions/cancel/", {"id": subscription_id, "reason": "Refund"}, format="json"
        )
        self.assertEqual(cancel.status_code, 200)
        self.assertFalse(self.supplier.get(f"{API}/supplier/subscription/").data["has_active_plan"])

    def test_expire_command_marks_finished_plans(self):
        subscription = give_plan(self.profile, self.plan)
        SupplierSubscription.objects.filter(pk=subscription.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        call_command("expire_subscriptions", stdout=StringIO())
        subscription.refresh_from_db()
        self.assertEqual(subscription.status, "EXPIRED")

    def test_admin_search_expiring_soon(self):
        soon = give_plan(self.profile, self.plan)
        SupplierSubscription.objects.filter(pk=soon.pk).update(expires_at=timezone.now() + timedelta(days=3))
        _, other = make_supplier("other@test.com")
        give_plan(other, self.plan)

        response = self.admin.post(f"{API}/admin/subscriptions/search/", {"expiring_within_days": 7}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["id"], soon.id)

    def test_seed_plans_is_safe_to_run_twice(self):
        call_command("seed_plans", stdout=StringIO())
        count = SubscriptionPlan.objects.count()
        call_command("seed_plans", stdout=StringIO())
        self.assertEqual(SubscriptionPlan.objects.count(), count)


# ===========================================================================
# 3. Supplier listings
# ===========================================================================

class ListingTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.supplier_user, self.profile = make_supplier()
        self.api = client_for(self.supplier_user)

    def test_create_draft_listing(self):
        data = self.create_listing(self.api)
        self.assertEqual(data["status"], "DRAFT")
        self.assertEqual(data["category"]["name"], "Photography")
        self.assertEqual(data["cities"][0]["name"], "Pune")
        self.assertEqual(data["media"], [])

    def test_create_checks_category_and_cities(self):
        inactive = Category.objects.create(name="Old", is_active=False)
        response = self.api.post(
            f"{API}/supplier/listings/create/",
            {"category_id": inactive.id, "title": "X", "price": "10", "city_ids": [999999]},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("category_id", response.data["errors"])
        self.assertIn("city_ids", response.data["errors"])

    def test_negative_price_is_rejected(self):
        response = self.api.post(
            f"{API}/supplier/listings/create/",
            {"category_id": self.photography.id, "title": "X", "price": "-1"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_my_listing_search_filters_by_status(self):
        self.create_listing(self.api)
        self.create_listing(self.api, title="Second")
        response = self.api.post(f"{API}/supplier/listings/search/", {"status": "DRAFT"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 2)

    def test_other_supplier_cannot_touch_my_listing(self):
        listing_id = self.create_listing(self.api)["id"]
        other = client_for(make_supplier("other@test.com")[0])
        for path in ("detail", "update", "delete", "submit"):
            response = other.post(f"{API}/supplier/listings/{path}/", {"id": listing_id}, format="json")
            self.assertEqual(response.status_code, 404, path)
        self.assertEqual(self.upload(other, listing_id).status_code, 404)

    def test_customer_cannot_use_supplier_listing_apis(self):
        customer = client_for(make_user("c@test.com"))
        self.assertEqual(customer.post(f"{API}/supplier/listings/search/", {}, format="json").status_code, 403)

    def test_update_listing(self):
        listing_id = self.create_listing(self.api)["id"]
        response = self.api.post(
            f"{API}/supplier/listings/update/",
            {"id": listing_id, "price": "30000", "city_ids": [self.pune.id, self.mumbai.id]},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["price"], "30000.00")
        self.assertEqual(len(response.data["cities"]), 2)

    def test_delete_listing_removes_files(self):
        listing_id = self.create_listing(self.api)["id"]
        path = self.upload(self.api, listing_id).data["file"]
        response = self.api.post(f"{API}/supplier/listings/delete/", {"id": listing_id}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Listing.objects.filter(pk=listing_id).exists())
        self.assertFalse(os.path.exists(os.path.join(TEST_MEDIA_ROOT, path)))


# ===========================================================================
# 4. Photos and videos
# ===========================================================================

class MediaTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.supplier_user, self.profile = make_supplier()
        self.api = client_for(self.supplier_user)
        self.listing_id = self.create_listing(self.api)["id"]

    def test_photo_upload_saves_path_and_first_photo_is_cover(self):
        response = self.upload(self.api, self.listing_id)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["media_type"], "IMAGE")
        self.assertRegex(response.data["file"], rf"^listings/listing{self.listing_id}/image_[0-9a-f]{{8}}\.png$")
        self.assertTrue(response.data["file_url"].startswith("http"))
        self.assertTrue(response.data["is_cover"])
        second = self.upload(self.api, self.listing_id, image(JPG_BYTES, "b.jpg"))
        self.assertFalse(second.data["is_cover"])

    def test_video_upload(self):
        response = self.upload(self.api, self.listing_id, SimpleUploadedFile("v.mp4", MP4_BYTES))
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["media_type"], "VIDEO")
        self.assertTrue(response.data["file"].endswith(".mp4"))
        self.assertFalse(response.data["is_cover"])

    def test_wrong_file_type_is_rejected(self):
        response = self.upload(self.api, self.listing_id, SimpleUploadedFile("x.png", EXE_BYTES))
        self.assertEqual(response.status_code, 400)
        self.assertIn("file", response.data["errors"])

    def test_photo_count_limit(self):
        with self.settings(LISTING_MAX_IMAGES=1):
            self.assertEqual(self.upload(self.api, self.listing_id).status_code, 201)
            self.assertEqual(self.upload(self.api, self.listing_id).status_code, 400)

    def test_set_cover_reorder_and_delete(self):
        first = self.upload(self.api, self.listing_id).data
        second = self.upload(self.api, self.listing_id).data

        cover = self.api.post(f"{API}/supplier/listings/media/set-cover/", {"id": second["id"]}, format="json")
        self.assertEqual(cover.status_code, 200)
        self.assertFalse(ListingMedia.objects.get(pk=first["id"]).is_cover)

        order = self.api.post(
            f"{API}/supplier/listings/media/reorder/",
            {"listing_id": self.listing_id, "media_ids": [second["id"], first["id"]]},
            format="json",
        )
        self.assertEqual(order.status_code, 200, order.data)
        self.assertEqual([item["id"] for item in order.data], [second["id"], first["id"]])

        bad = self.api.post(
            f"{API}/supplier/listings/media/reorder/",
            {"listing_id": self.listing_id, "media_ids": [first["id"]]},
            format="json",
        )
        self.assertEqual(bad.status_code, 400)

        delete = self.api.post(f"{API}/supplier/listings/media/delete/", {"id": second["id"]}, format="json")
        self.assertEqual(delete.status_code, 200)
        self.assertTrue(ListingMedia.objects.get(pk=first["id"]).is_cover)  # next photo becomes cover

    def test_other_supplier_cannot_delete_my_media(self):
        media_id = self.upload(self.api, self.listing_id).data["id"]
        other = client_for(make_supplier("other@test.com")[0])
        response = other.post(f"{API}/supplier/listings/media/delete/", {"id": media_id}, format="json")
        self.assertEqual(response.status_code, 404)


# ===========================================================================
# 5. Submit, approval, pause / resume, plan limits
# ===========================================================================

class PublishingTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.admin = client_for(make_admin())
        self.supplier_user, self.profile = make_supplier()
        self.api = client_for(self.supplier_user)

    def submit(self, listing_id):
        return self.api.post(f"{API}/supplier/listings/submit/", {"id": listing_id}, format="json")

    def test_submit_needs_a_photo(self):
        give_plan(self.profile)
        listing_id = self.create_listing(self.api)["id"]
        response = self.submit(listing_id)
        self.assertEqual(response.status_code, 400)
        self.assertIn("photo", response.data["message"])

    def test_submit_needs_a_running_plan(self):
        listing_id = self.create_listing(self.api)["id"]
        self.upload(self.api, listing_id)
        response = self.submit(listing_id)
        self.assertEqual(response.status_code, 400)
        self.assertIn("subscription", response.data["message"])

    def test_submit_needs_approved_supplier(self):
        user, profile = make_supplier("pending@test.com", status=SupplierProfile.ApprovalStatus.PENDING)
        give_plan(profile)
        api = client_for(user)
        listing_id = self.create_listing(api)["id"]
        self.upload(api, listing_id)
        response = api.post(f"{API}/supplier/listings/submit/", {"id": listing_id}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("approved", response.data["message"])

    def test_plan_limit_is_enforced(self):
        give_plan(self.profile, make_plan(name="Tiny", limit=1))
        first = self.create_listing(self.api)["id"]
        second = self.create_listing(self.api, title="Second")["id"]
        self.upload(self.api, first)
        self.upload(self.api, second)
        self.assertEqual(self.submit(first).status_code, 200)
        response = self.submit(second)
        self.assertEqual(response.status_code, 400)
        self.assertIn("allows 1", response.data["message"])

    def test_full_flow_submit_approve_pause_resume(self):
        give_plan(self.profile)
        listing_id = self.make_live_listing(self.api, self.admin)
        self.assertEqual(Listing.objects.get(pk=listing_id).status, "APPROVED")
        self.assertTrue(AuditLog.objects.filter(action="listing.approve", target_id=str(listing_id)).exists())

        pause = self.api.post(f"{API}/supplier/listings/pause/", {"id": listing_id}, format="json")
        self.assertEqual(pause.data["status"], "PAUSED")
        resume = self.api.post(f"{API}/supplier/listings/resume/", {"id": listing_id}, format="json")
        self.assertEqual(resume.status_code, 200, resume.data)
        self.assertEqual(resume.data["status"], "APPROVED")

    def test_cannot_edit_while_waiting_for_review(self):
        give_plan(self.profile)
        listing_id = self.create_listing(self.api)["id"]
        self.upload(self.api, listing_id)
        self.submit(listing_id)
        response = self.api.post(f"{API}/supplier/listings/update/", {"id": listing_id, "title": "New"}, format="json")
        self.assertEqual(response.status_code, 409)

    def test_editing_a_live_listing_sends_it_back_to_draft(self):
        give_plan(self.profile)
        listing_id = self.make_live_listing(self.api, self.admin)
        response = self.api.post(f"{API}/supplier/listings/update/", {"id": listing_id, "price": "1"}, format="json")
        self.assertEqual(response.data["status"], "DRAFT")

    def test_reject_needs_reason_and_supplier_sees_it(self):
        give_plan(self.profile)
        listing_id = self.create_listing(self.api)["id"]
        self.upload(self.api, listing_id)
        self.submit(listing_id)

        no_reason = self.admin.post(f"{API}/admin/listings/reject/", {"id": listing_id}, format="json")
        self.assertEqual(no_reason.status_code, 400)
        rejected = self.admin.post(
            f"{API}/admin/listings/reject/", {"id": listing_id, "reason": "Photos are blurry"}, format="json"
        )
        self.assertEqual(rejected.status_code, 200)
        mine = self.api.post(f"{API}/supplier/listings/detail/", {"id": listing_id}, format="json").data
        self.assertEqual(mine["status"], "REJECTED")
        self.assertEqual(mine["status_reason"], "Photos are blurry")
        self.assertEqual(self.submit(listing_id).status_code, 200)  # can submit again

    def test_admin_cannot_approve_a_draft(self):
        listing_id = self.create_listing(self.api)["id"]
        response = self.admin.post(f"{API}/admin/listings/approve/", {"id": listing_id}, format="json")
        self.assertEqual(response.status_code, 409)

    def test_admin_queue_shows_pending_listings(self):
        give_plan(self.profile)
        listing_id = self.create_listing(self.api)["id"]
        self.upload(self.api, listing_id)
        self.submit(listing_id)
        response = self.admin.post(f"{API}/admin/listings/search/", {"status": "PENDING_APPROVAL"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["business_name"], "Shree Photo")
        detail = self.admin.post(f"{API}/admin/listings/detail/", {"id": listing_id}, format="json")
        self.assertEqual(detail.data["supplier_email"], "supplier@test.com")


# ===========================================================================
# 6. Customer browse
# ===========================================================================

class BrowseTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.admin = client_for(make_admin())
        self.supplier_user, self.profile = make_supplier()
        self.api = client_for(self.supplier_user)
        self.subscription = give_plan(self.profile, make_plan(name="Big", limit=10))

        self.cheap = self.make_live_listing(self.api, self.admin, title="Budget Photos", price="10000")
        self.costly = self.make_live_listing(
            self.api, self.admin, title="Royal Band", price="90000",
            category_id=self.band.id, city_ids=[self.mumbai.id],
        )
        self.draft = self.create_listing(self.api, title="Hidden Draft")["id"]

    def search(self, **body):
        return self.client.post(f"{API}/browse/listings/search/", body, format="json")

    def ids(self, response):
        return [item["id"] for item in response.data["results"]]

    def test_browse_works_without_login_and_shows_only_live_listings(self):
        response = self.search()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertCountEqual(self.ids(response), [self.cheap, self.costly])

    def test_expired_token_does_not_break_public_browse(self):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer not-a-real-token")
        self.assertEqual(self.search().status_code, 200)

    def test_filters_and_sort(self):
        self.assertEqual(self.ids(self.search(category_id=self.band.id)), [self.costly])
        self.assertEqual(self.ids(self.search(city_id=self.pune.id)), [self.cheap])
        self.assertEqual(self.ids(self.search(max_price="20000")), [self.cheap])
        self.assertEqual(self.ids(self.search(search="royal")), [self.costly])
        self.assertEqual(self.ids(self.search(sort="price_high")), [self.costly, self.cheap])
        self.assertEqual(self.ids(self.search(sort="price_low")), [self.cheap, self.costly])
        self.assertEqual(self.search(min_price="5", max_price="1").status_code, 400)

    def test_listing_card_has_cover_photo(self):
        card = self.search(category_id=self.band.id).data["results"][0]
        self.assertIsNotNone(card["cover"])
        self.assertTrue(card["cover"]["file"].startswith(f"listings/listing{self.costly}/"))

    def test_detail_hides_supplier_contact(self):
        response = self.client.post(f"{API}/browse/listings/detail/", {"id": self.cheap}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["supplier"]["business_name"], "Shree Photo")
        text = str(response.data)
        self.assertNotIn("supplier@test.com", text)
        self.assertNotIn("+919800000000", text)

    def test_draft_detail_is_404(self):
        response = self.client.post(f"{API}/browse/listings/detail/", {"id": self.draft}, format="json")
        self.assertEqual(response.status_code, 404)

    def test_listings_hide_when_subscription_ends(self):
        SupplierSubscription.objects.filter(pk=self.subscription.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        self.assertEqual(self.search().data["count"], 0)

    def test_listings_hide_when_supplier_blocked(self):
        self.profile.approval_status = SupplierProfile.ApprovalStatus.BLOCKED
        self.profile.save()
        self.assertEqual(self.search().data["count"], 0)

    def test_listings_hide_when_paused(self):
        self.api.post(f"{API}/supplier/listings/pause/", {"id": self.cheap}, format="json")
        self.assertEqual(self.ids(self.search()), [self.costly])

    def test_category_counts(self):
        response = self.client.get(f"{API}/browse/categories/")
        self.assertEqual(response.status_code, 200)
        counts = {item["name"]: item["listing_count"] for item in response.data}
        self.assertEqual(counts, {"Band": 1, "Photography": 1})

    def test_no_api_has_an_id_in_the_url(self):
        from django.urls import get_resolver

        def walk(patterns, prefix=""):
            for pattern in patterns:
                route = prefix + str(pattern.pattern)
                if hasattr(pattern, "url_patterns"):
                    yield from walk(pattern.url_patterns, route)
                else:
                    yield route

        for route in walk(get_resolver().url_patterns):
            if route.startswith("api/"):
                self.assertNotIn("<", route, route)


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
    print(f"BATCH 2 RESULT: {result.testsRun - failed}/{result.testsRun} passed")
    print("ALL TESTS PASSED" if failed == 0 else f"{failed} TEST(S) FAILED - paste this output back")
    print("=" * 60)
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    run()
