"""
Batch 1 tests: settings, common, accounts, catalog (events), adminpanel.

Run from the project folder (where manage.py is):

    python scripts/test_batch_1.py

It creates a separate MySQL test database (test_<DB_NAME>), runs every test,
deletes the test database and prints a summary. Your real data is not touched.
Uploaded files go to a temporary folder (no AWS account is needed) and the S3
storage class is checked with a fake S3 client.
"""
import os
import re
import shutil
import sys
import tempfile
import unittest
from io import BytesIO, StringIO
from pathlib import Path
from unittest import mock

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.core import mail  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.core.files.base import ContentFile  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.test import TestCase, override_settings  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from accounts.models import CustomerProfile, OTPChallenge, SupplierDocument, SupplierProfile, User  # noqa: E402
from adminpanel.models import AuditLog  # noqa: E402
from accounts.services import detect_file_type  # noqa: E402
from common.storage.s3 import S3Storage, file_url  # noqa: E402
from events.models import Category, EventType  # noqa: E402
from locations.models import City, State  # noqa: E402

PASSWORD = "Str0ng!Passw0rd"
API = "/api/v1"

PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
EXE_BYTES = b"MZ\x90\x00" + b"\x00" * 32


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


def make_supplier(email="supplier@test.com", status=SupplierProfile.ApprovalStatus.PENDING):
    user = make_user(email, role=User.Role.SUPPLIER)
    profile = SupplierProfile.objects.create(
        user=user, business_name="Shree Photo Studio", approval_status=status
    )
    return user, profile


def client_for(user):
    """API client logged in with a real JWT access token."""
    client = APIClient()
    response = client.post(f"{API}/auth/login/", {"email": user.email, "password": PASSWORD}, format="json")
    assert response.status_code == 200, response.data
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
    client.refresh_token = response.data["refresh"]
    return client


def last_otp_code():
    """Read the OTP from the last email (tests use an in-memory mailbox)."""
    return re.search(r"code is (\d+)", mail.outbox[-1].body).group(1)


TEST_MEDIA_ROOT = tempfile.mkdtemp(prefix="event_test_media_")
LOCAL_STORAGE = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": TEST_MEDIA_ROOT, "base_url": "/media/", "allow_overwrite": True},
    },
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


@override_settings(STORAGES=LOCAL_STORAGE, MEDIA_ROOT=TEST_MEDIA_ROOT)
class BaseTest(TestCase):
    def setUp(self):
        cache.clear()  # reset rate-limit counters between tests
        self.client = APIClient()


# ===========================================================================
# 1. Common: health, errors, S3 helpers, file checks
# ===========================================================================

class CommonTests(BaseTest):
    def test_health_check_is_public_and_ok(self):
        response = self.client.get(f"{API}/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {"status": "ok", "database": "ok"})

    def test_error_format_has_message_and_errors(self):
        response = self.client.post(f"{API}/auth/register/", {}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("message", response.data)
        self.assertIn("email", response.data["errors"])
        self.assertIn("password", response.data["errors"])

    def test_protected_api_without_token_returns_401(self):
        response = self.client.get(f"{API}/auth/me/")
        self.assertEqual(response.status_code, 401)
        self.assertIn("message", response.data)

    def test_no_api_has_an_id_in_the_url(self):
        from django.urls import get_resolver

        def walk(patterns, prefix=""):
            for pattern in patterns:
                route = prefix + str(pattern.pattern)
                if hasattr(pattern, "url_patterns"):
                    yield from walk(pattern.url_patterns, route)
                else:
                    yield route

        routes = [route for route in walk(get_resolver().url_patterns) if route.startswith("api/")]
        self.assertTrue(routes)
        for route in routes:
            self.assertNotIn("<", route, f"{route} has a value in the URL")

    def test_django_admin_site_is_not_installed(self):
        from django.conf import settings

        self.assertNotIn("django.contrib.admin", settings.INSTALLED_APPS)
        self.assertEqual(self.client.get("/admin/").status_code, 404)

    def test_s3_storage_uploads_and_makes_temporary_links(self):
        fake_client = mock.Mock()
        fake_client.generate_presigned_url.return_value = "https://bucket.s3.amazonaws.com/profile/user1.jpg?sig=1"
        storage = S3Storage()
        storage._client = fake_client

        with self.settings(AWS_S3_BUCKET="test-bucket"):
            name = storage.save("profile/user1.jpg", ContentFile(b"data"))
            url = storage.url(name)

        self.assertEqual(name, "profile/user1.jpg")  # same path = replace, no random suffix
        upload = fake_client.upload_fileobj.call_args.kwargs
        self.assertEqual(upload["Bucket"], "test-bucket")
        self.assertEqual(upload["Key"], "profile/user1.jpg")
        self.assertEqual(upload["ExtraArgs"]["ContentType"], "image/jpeg")
        self.assertIn("sig=", url)

    def test_file_url_is_none_without_file(self):
        self.assertIsNone(file_url(None))
        self.assertIsNone(file_url(User(email="x@test.com").photo))

    def test_file_type_is_detected_from_content_not_name(self):
        self.assertEqual(detect_file_type(BytesIO(PDF_BYTES)), "pdf")
        self.assertEqual(detect_file_type(BytesIO(PNG_BYTES)), "png")
        self.assertIsNone(detect_file_type(BytesIO(EXE_BYTES)))


# ===========================================================================
# 2. Registration
# ===========================================================================

@override_settings(REGISTER_OTP_REQUIRED=False)  # batch 9: OTP-first sign-up is tested in test_batch_9.py
class RegistrationTests(BaseTest):
    def test_customer_can_register_and_gets_profile(self):
        response = self.client.post(
            f"{API}/auth/register/",
            {"email": "  Ravi@Test.com ", "password": PASSWORD, "phone": "+919876543210", "full_name": "Ravi"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["email"], "ravi@test.com")
        self.assertEqual(response.data["role"], "CUSTOMER")
        self.assertNotIn("password", response.data)
        user = User.objects.get(email="ravi@test.com")
        self.assertEqual(CustomerProfile.objects.get(user=user).full_name, "Ravi")

    def test_register_always_makes_a_customer(self):
        # Batch 10: one sign-up. A "role" sent by the app is ignored; suppliers apply later.
        response = self.client.post(
            f"{API}/auth/register/", {"email": "sup@test.com", "password": PASSWORD, "role": "SUPPLIER"}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["role"], "CUSTOMER")

    def test_duplicate_email_is_rejected(self):
        make_user("dup@test.com")
        response = self.client.post(
            f"{API}/auth/register/", {"email": "DUP@test.com", "password": PASSWORD}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("email", response.data["errors"])

    def test_weak_password_is_rejected(self):
        response = self.client.post(
            f"{API}/auth/register/", {"email": "weak@test.com", "password": "12345678"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.data["errors"])

    def test_bad_phone_is_rejected(self):
        response = self.client.post(
            f"{API}/auth/register/",
            {"email": "p@test.com", "password": PASSWORD, "phone": "abc"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("phone", response.data["errors"])

    def test_role_cannot_be_chosen_by_the_app(self):
        response = self.client.post(
            f"{API}/auth/register/",
            {"email": "hacker@test.com", "password": PASSWORD, "role": "ADMIN"},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(User.objects.get(email="hacker@test.com").role, "CUSTOMER")


# ===========================================================================
# 3. Login, refresh, logout
# ===========================================================================

class LoginTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.user = make_user("login@test.com")

    def login(self, email="login@test.com", password=PASSWORD):
        return self.client.post(f"{API}/auth/login/", {"email": email, "password": password}, format="json")

    def test_login_returns_tokens_and_user(self):
        response = self.login(email="LOGIN@test.com")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)
        self.assertEqual(response.data["user"]["role"], "CUSTOMER")

    def test_token_contains_role(self):
        from rest_framework_simplejwt.tokens import AccessToken

        access = AccessToken(self.login().data["access"])
        self.assertEqual(access["role"], "CUSTOMER")

    def test_wrong_password_returns_401(self):
        response = self.login(password="wrong-password")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.data["message"], "Invalid email or password.")

    def test_blocked_user_cannot_login(self):
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.login().status_code, 401)

    def test_refresh_gives_new_tokens_and_old_refresh_stops_working(self):
        refresh = self.login().data["refresh"]
        response = self.client.post(f"{API}/auth/token/refresh/", {"refresh": refresh}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn("access", response.data)
        again = self.client.post(f"{API}/auth/token/refresh/", {"refresh": refresh}, format="json")
        self.assertEqual(again.status_code, 401)

    def test_logout_blacklists_refresh_token(self):
        client = client_for(self.user)
        response = client.post(f"{API}/auth/logout/", {"refresh": client.refresh_token}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        refresh = self.client.post(f"{API}/auth/token/refresh/", {"refresh": client.refresh_token}, format="json")
        self.assertEqual(refresh.status_code, 401)

    def test_cannot_logout_with_someone_elses_token(self):
        other = make_user("other@test.com")
        other_refresh = client_for(other).refresh_token
        response = client_for(self.user).post(f"{API}/auth/logout/", {"refresh": other_refresh}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_login_is_rate_limited(self):
        statuses = [self.login(password="wrong").status_code for _ in range(12)]
        self.assertIn(429, statuses)


# ===========================================================================
# 4. My account, password, OTP
# ===========================================================================

class MyAccountTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.user = make_user("me@test.com")
        self.api = client_for(self.user)

    def test_me_returns_my_account(self):
        response = self.api.get(f"{API}/auth/me/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["email"], "me@test.com")
        self.assertFalse(response.data["is_verified"])

    def test_me_patch_updates_only_allowed_fields(self):
        response = self.api.patch(
            f"{API}/auth/me/", {"first_name": "Asha", "role": "ADMIN", "email": "x@test.com"}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Asha")
        self.assertEqual(self.user.role, "CUSTOMER")
        self.assertEqual(self.user.email, "me@test.com")

    def test_change_password_and_old_sessions_are_logged_out(self):
        response = self.api.post(
            f"{API}/auth/password/change/",
            {"old_password": PASSWORD, "new_password": "N3w!Passw0rd#"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        refresh = self.client.post(f"{API}/auth/token/refresh/", {"refresh": self.api.refresh_token}, format="json")
        self.assertEqual(refresh.status_code, 401)
        login = self.client.post(
            f"{API}/auth/login/", {"email": "me@test.com", "password": "N3w!Passw0rd#"}, format="json"
        )
        self.assertEqual(login.status_code, 200)

    def test_change_password_needs_correct_old_password(self):
        response = self.api.post(
            f"{API}/auth/password/change/",
            {"old_password": "wrong", "new_password": "N3w!Passw0rd#"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("old_password", response.data["errors"])

    def test_otp_send_and_verify_marks_account_verified(self):
        response = self.api.post(f"{API}/auth/otp/send/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(len(mail.outbox), 1)

        code = last_otp_code()
        challenge = OTPChallenge.objects.get(user=self.user)
        self.assertNotEqual(challenge.code_hash, code)  # only the hash is stored

        response = self.api.post(f"{API}/auth/otp/verify/", {"otp": code}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_verified)

    def test_wrong_otp_is_rejected_and_counted(self):
        self.api.post(f"{API}/auth/otp/send/", {}, format="json")
        code = last_otp_code()
        wrong = "000000" if code != "000000" else "111111"
        response = self.api.post(f"{API}/auth/otp/verify/", {"otp": wrong}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(OTPChallenge.objects.get(user=self.user).attempts, 1)

    def test_otp_locks_after_max_attempts(self):
        self.api.post(f"{API}/auth/otp/send/", {}, format="json")
        code = last_otp_code()
        OTPChallenge.objects.filter(user=self.user).update(attempts=5)
        cache.clear()
        response = self.api.post(f"{API}/auth/otp/verify/", {"otp": code}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("Too many", response.data["message"])

    def test_otp_cannot_be_resent_immediately(self):
        self.api.post(f"{API}/auth/otp/send/", {}, format="json")
        response = self.api.post(f"{API}/auth/otp/send/", {}, format="json")
        self.assertEqual(response.status_code, 400)


# ===========================================================================
# 5. Forgot / reset password
# ===========================================================================

class ForgotPasswordTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.user = make_user("forgot@test.com")

    def test_full_reset_flow(self):
        response = self.client.post(f"{API}/auth/password/forgot/", {"email": "forgot@test.com"}, format="json")
        self.assertEqual(response.status_code, 200)
        code = last_otp_code()

        response = self.client.post(
            f"{API}/auth/password/reset/",
            {"email": "forgot@test.com", "otp": code, "new_password": "Brand!New9Pass"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Brand!New9Pass"))

    def test_unknown_email_gets_same_answer_and_no_email(self):
        known = self.client.post(f"{API}/auth/password/forgot/", {"email": "forgot@test.com"}, format="json")
        unknown = self.client.post(f"{API}/auth/password/forgot/", {"email": "nobody@test.com"}, format="json")
        self.assertEqual(known.data, unknown.data)
        self.assertEqual(len(mail.outbox), 1)

    def test_reset_with_wrong_code_fails(self):
        self.client.post(f"{API}/auth/password/forgot/", {"email": "forgot@test.com"}, format="json")
        code = last_otp_code()
        wrong = "000000" if code != "000000" else "111111"
        response = self.client.post(
            f"{API}/auth/password/reset/",
            {"email": "forgot@test.com", "otp": wrong, "new_password": "Brand!New9Pass"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))


# ===========================================================================
# 6. Role separation (#A #S #C)
# ===========================================================================

class RolePermissionTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.customer = client_for(make_user("c@test.com"))
        self.supplier = client_for(make_user("s@test.com", role=User.Role.SUPPLIER))
        self.admin = client_for(make_admin())

    def test_customer_profile_is_for_customers_and_suppliers(self):
        # Batch 10: a supplier is also a customer, so the customer side is open to them.
        self.assertEqual(self.customer.get(f"{API}/customer/profile/").status_code, 200)
        self.assertEqual(self.supplier.get(f"{API}/customer/profile/").status_code, 200)
        self.assertEqual(self.admin.get(f"{API}/customer/profile/").status_code, 403)

    def test_supplier_profile_is_supplier_only(self):
        self.assertEqual(self.customer.get(f"{API}/supplier/profile/").status_code, 403)
        self.assertEqual(self.admin.get(f"{API}/supplier/profile/").status_code, 403)

    def test_admin_apis_are_admin_only(self):
        for client in (self.customer, self.supplier):
            self.assertEqual(client.post(f"{API}/admin/suppliers/search/", {}, format="json").status_code, 403)
            self.assertEqual(client.post(f"{API}/admin/users/search/", {}, format="json").status_code, 403)
            self.assertEqual(client.get(f"{API}/admin/catalog/categories/").status_code, 403)
            self.assertEqual(client.post(f"{API}/admin/audit-logs/search/", {}, format="json").status_code, 403)
        self.assertEqual(self.admin.post(f"{API}/admin/users/search/", {}, format="json").status_code, 200)

    def test_createsuperuser_makes_admin_role(self):
        admin = User.objects.get(email="admin@test.com")
        self.assertEqual(admin.role, "ADMIN")
        self.assertTrue(admin.is_staff)


# ===========================================================================
# 7. Customer and supplier profiles
# ===========================================================================

class ProfileTests(BaseTest):
    def test_customer_updates_profile(self):
        api = client_for(make_user("cp@test.com"))
        pune = City.objects.create(name="Pune", state=get_state())
        response = api.patch(
            f"{API}/customer/profile/", {"full_name": "Meera", "city_id": pune.id, "pincode": "411045"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["full_name"], "Meera")
        self.assertEqual(response.data["city"], "Pune")
        self.assertEqual(response.data["state"], "Maharashtra")
        self.assertEqual(response.data["pincode"], "411045")

    def test_supplier_creates_profile_once(self):
        api = client_for(make_user("sp@test.com", role=User.Role.SUPPLIER))
        self.assertEqual(api.get(f"{API}/supplier/profile/").status_code, 404)

        nagpur = City.objects.create(name="Nagpur", state=get_state())
        body = {"business_name": "Sur Band", "city_id": nagpur.id, "pincode": "440001", "approval_status": "APPROVED"}
        response = api.post(f"{API}/supplier/profile/", body, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["approval_status"], "PENDING")  # cannot self-approve

        again = api.post(f"{API}/supplier/profile/", body, format="json")
        self.assertEqual(again.status_code, 409)

    def test_supplier_profile_requires_business_name_and_city(self):
        api = client_for(make_user("sp2@test.com", role=User.Role.SUPPLIER))
        response = api.post(f"{API}/supplier/profile/", {}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("business_name", response.data["errors"])
        self.assertIn("city_id", response.data["errors"])

    def test_rejected_supplier_goes_back_to_pending_after_edit(self):
        user, profile = make_supplier(status=SupplierProfile.ApprovalStatus.REJECTED)
        response = client_for(user).patch(f"{API}/supplier/profile/", {"about": "Updated"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["approval_status"], "PENDING")


# ===========================================================================
# 8. Supplier KYC documents (S3 is faked)
# ===========================================================================

class KYCDocumentTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.user, self.profile = make_supplier()
        self.api = client_for(self.user)

    def upload(self, content=PDF_BYTES, name="pan.pdf", api=None):
        file = SimpleUploadedFile(name, content, content_type="application/pdf")
        return (api or self.api).post(
            f"{API}/supplier/kyc-documents/upload/",
            {"document_type": "ID_PROOF", "file": file},
            format="multipart",
        )

    def test_supplier_uploads_pdf(self):
        response = self.upload()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["content_type"], "application/pdf")
        self.assertRegex(response.data["file"], rf"^kyc/supplier{self.profile.id}/id_proof_[0-9a-f]{{8}}\.pdf$")
        self.assertTrue(response.data["file_url"].endswith(response.data["file"]))

        document = SupplierDocument.objects.get()
        self.assertEqual(document.file.name, response.data["file"])  # only the path is saved
        self.assertTrue(os.path.exists(os.path.join(TEST_MEDIA_ROOT, document.file.name)))

    def test_fake_pdf_is_rejected(self):
        response = self.upload(content=EXE_BYTES, name="virus.pdf")
        self.assertEqual(response.status_code, 400)
        self.assertIn("file", response.data["errors"])
        self.assertFalse(SupplierDocument.objects.exists())

    def test_too_big_file_is_rejected(self):
        with self.settings(KYC_MAX_UPLOAD_MB=0):
            response = self.upload()
        self.assertEqual(response.status_code, 400)

    def test_supplier_lists_only_own_documents(self):
        self.upload()
        other_user, _ = make_supplier("other-sup@test.com")
        self.upload(api=client_for(other_user))
        response = self.api.get(f"{API}/supplier/kyc-documents/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)

    def test_supplier_cannot_delete_other_suppliers_document(self):
        other_user, _ = make_supplier("other-sup@test.com")
        self.upload(api=client_for(other_user))
        document = SupplierDocument.objects.get()
        response = self.api.post(f"{API}/supplier/kyc-documents/delete/", {"id": document.id}, format="json")
        self.assertEqual(response.status_code, 404)
        self.assertTrue(SupplierDocument.objects.filter(id=document.id).exists())

    def test_supplier_deletes_own_document_and_file(self):
        data = self.upload().data
        response = self.api.post(f"{API}/supplier/kyc-documents/delete/", {"id": data["id"]}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(SupplierDocument.objects.exists())
        self.assertFalse(os.path.exists(os.path.join(TEST_MEDIA_ROOT, data["file"])))

    def test_delete_needs_an_id(self):
        response = self.api.post(f"{API}/supplier/kyc-documents/delete/", {}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("id", response.data["errors"])

    def test_documents_are_locked_after_approval(self):
        document_id = self.upload().data["id"]
        self.profile.approval_status = SupplierProfile.ApprovalStatus.APPROVED
        self.profile.save()
        response = self.api.post(f"{API}/supplier/kyc-documents/delete/", {"id": document_id}, format="json")
        self.assertEqual(response.status_code, 409)


# ===========================================================================
# 8b. Profile photo (every role)
# ===========================================================================

class ProfilePhotoTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.user = make_user("photo@test.com")
        self.api = client_for(self.user)

    def upload(self, content=PNG_BYTES, name="me.png"):
        file = SimpleUploadedFile(name, content, content_type="image/png")
        return self.api.post(f"{API}/auth/me/photo/upload/", {"file": file}, format="multipart")

    def test_upload_photo_saves_path_and_returns_temporary_url(self):
        response = self.upload()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["photo"], f"profile/user{self.user.id}.png")
        self.assertTrue(response.data["photo_url"].startswith("http"))

        self.user.refresh_from_db()
        self.assertEqual(self.user.photo.name, f"profile/user{self.user.id}.png")  # no URL in the database

    def test_photo_shows_in_me_and_customer_profile(self):
        self.upload()
        self.assertEqual(self.api.get(f"{API}/auth/me/").data["photo"], f"profile/user{self.user.id}.png")
        profile = self.api.get(f"{API}/customer/profile/").data
        self.assertEqual(profile["photo"], f"profile/user{self.user.id}.png")
        self.assertIsNotNone(profile["photo_url"])

    def test_new_photo_replaces_old_one(self):
        self.upload()
        self.upload(content=b"\xff\xd8\xff\xe0" + b"\x00" * 32, name="new.jpg")
        self.user.refresh_from_db()
        self.assertEqual(self.user.photo.name, f"profile/user{self.user.id}.jpg")
        self.assertFalse(os.path.exists(os.path.join(TEST_MEDIA_ROOT, f"profile/user{self.user.id}.png")))

    def test_pdf_is_not_a_photo(self):
        response = self.upload(content=PDF_BYTES, name="me.png")
        self.assertEqual(response.status_code, 400)

    def test_delete_photo(self):
        self.upload()
        response = self.api.post(f"{API}/auth/me/photo/delete/", {}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data["photo"])
        self.assertIsNone(response.data["photo_url"])

    def test_no_photo_gives_null(self):
        data = self.api.get(f"{API}/auth/me/").data
        self.assertIsNone(data["photo"])
        self.assertIsNone(data["photo_url"])


# ===========================================================================
# 9. Admin: supplier approval and user blocking
# ===========================================================================

class AdminSupplierTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.admin_user = make_admin()
        self.admin = client_for(self.admin_user)
        self.supplier_user, self.profile = make_supplier()

    def test_search_filters_by_status_and_text(self):
        make_supplier("approved@test.com", status=SupplierProfile.ApprovalStatus.APPROVED)
        response = self.admin.post(
            f"{API}/admin/suppliers/search/", {"approval_status": "PENDING", "search": "shree"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["email"], "supplier@test.com")

    def test_search_is_paginated(self):
        for number in range(3):
            make_supplier(f"s{number}@test.com")
        response = self.admin.post(f"{API}/admin/suppliers/search/", {"page_size": 2}, format="json")
        self.assertEqual(response.data["count"], 4)
        self.assertEqual(response.data["total_pages"], 2)
        self.assertEqual(len(response.data["results"]), 2)

    def test_detail_shows_documents(self):
        SupplierDocument.objects.create(
            supplier=self.profile, document_type="ID_PROOF", file=f"kyc/supplier{self.profile.id}/a.pdf",
            content_type="application/pdf", size_bytes=10,
        )
        response = self.admin.post(f"{API}/admin/suppliers/detail/", {"id": self.profile.id}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["documents"]), 1)
        self.assertEqual(response.data["documents"][0]["file"], f"kyc/supplier{self.profile.id}/a.pdf")
        self.assertIsNotNone(response.data["documents"][0]["file_url"])

    def test_approve_supplier_and_audit_log_is_written(self):
        response = self.admin.post(f"{API}/admin/suppliers/approve/", {"id": self.profile.id}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["approval_status"], "APPROVED")
        self.assertEqual(response.data["reviewed_by_email"], "admin@test.com")

        log = AuditLog.objects.get(action="supplier.approve")
        self.assertEqual(log.actor, self.admin_user)
        self.assertEqual(log.before["approval_status"], "PENDING")
        self.assertEqual(log.after["approval_status"], "APPROVED")

    def test_reject_needs_a_reason(self):
        response = self.admin.post(f"{API}/admin/suppliers/reject/", {"id": self.profile.id}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("reason", response.data["errors"])

        response = self.admin.post(
            f"{API}/admin/suppliers/reject/", {"id": self.profile.id, "reason": "PAN not clear"}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status_reason"], "PAN not clear")

    def test_cannot_approve_twice(self):
        self.admin.post(f"{API}/admin/suppliers/approve/", {"id": self.profile.id}, format="json")
        again = self.admin.post(f"{API}/admin/suppliers/approve/", {"id": self.profile.id}, format="json")
        self.assertEqual(again.status_code, 409)

    def test_block_supplier(self):
        response = self.admin.post(
            f"{API}/admin/suppliers/block/", {"id": self.profile.id, "reason": "Fake business"}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["approval_status"], "BLOCKED")

    def test_unknown_supplier_returns_404(self):
        response = self.admin.post(f"{API}/admin/suppliers/detail/", {"id": 999999}, format="json")
        self.assertEqual(response.status_code, 404)

    def test_user_search_by_role(self):
        make_user("cust@test.com")
        response = self.admin.post(f"{API}/admin/users/search/", {"role": "CUSTOMER"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)

    def test_block_user_logs_them_out_immediately(self):
        customer = make_user("bad@test.com")
        customer_api = client_for(customer)
        response = self.admin.post(f"{API}/admin/users/block/", {"id": customer.id, "reason": "Spam"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data["is_active"])

        self.assertEqual(customer_api.get(f"{API}/auth/me/").status_code, 401)
        refresh = self.client.post(f"{API}/auth/token/refresh/", {"refresh": customer_api.refresh_token}, format="json")
        self.assertEqual(refresh.status_code, 401)
        self.assertTrue(AuditLog.objects.filter(action="user.block", target_id=str(customer.id)).exists())

    def test_unblock_user(self):
        customer = make_user("bad@test.com", is_active=False)
        response = self.admin.post(f"{API}/admin/users/unblock/", {"id": customer.id}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["is_active"])

    def test_admin_cannot_block_self(self):
        response = self.admin.post(
            f"{API}/admin/users/block/", {"id": self.admin_user.id, "reason": "oops"}, format="json"
        )
        self.assertEqual(response.status_code, 400)


# ===========================================================================
# 10. Catalog (events app)
# ===========================================================================

class CatalogTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.admin = client_for(make_admin())
        Category.objects.create(name="Photography")
        Category.objects.create(name="Old Category", is_active=False)
        EventType.objects.create(name="Marriage")
        City.objects.create(name="Pune", state=get_state())

    def test_public_lists_show_only_active_items(self):
        categories = self.client.get(f"{API}/catalog/categories/")
        self.assertEqual(categories.status_code, 200)
        self.assertEqual([c["name"] for c in categories.data], ["Photography"])
        self.assertEqual(self.client.get(f"{API}/catalog/event-types/").data[0]["name"], "Marriage")
        self.assertEqual(self.client.get(f"{API}/catalog/cities/").data[0]["state"], "Maharashtra")

    def test_admin_list_shows_inactive_items(self):
        response = self.admin.get(f"{API}/admin/catalog/categories/")
        self.assertEqual(len(response.data), 2)

    def test_admin_creates_updates_and_deletes_category(self):
        created = self.admin.post(
            f"{API}/admin/catalog/categories/create/", {"name": "Band", "icon": "music"}, format="json"
        )
        self.assertEqual(created.status_code, 201, created.data)
        category_id = created.data["id"]

        detail = self.admin.post(f"{API}/admin/catalog/categories/detail/", {"id": category_id}, format="json")
        self.assertEqual(detail.data["name"], "Band")

        updated = self.admin.post(
            f"{API}/admin/catalog/categories/update/", {"id": category_id, "is_active": False}, format="json"
        )
        self.assertEqual(updated.status_code, 200)
        self.assertFalse(updated.data["is_active"])

        deleted = self.admin.post(f"{API}/admin/catalog/categories/delete/", {"id": category_id}, format="json")
        self.assertEqual(deleted.status_code, 200)
        self.assertFalse(Category.objects.filter(id=category_id).exists())

        actions = list(AuditLog.objects.filter(target_type="Category").values_list("action", flat=True))
        self.assertCountEqual(actions, ["category.create", "category.update", "category.delete"])

    def test_duplicate_names_are_rejected(self):
        response = self.admin.post(f"{API}/admin/catalog/categories/create/", {"name": "photography"}, format="json")
        self.assertEqual(response.status_code, 400)
        response = self.admin.post(f"{API}/admin/catalog/event-types/create/", {"name": "MARRIAGE"}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_update_without_id_is_rejected(self):
        response = self.admin.post(f"{API}/admin/catalog/cities/update/", {"name": "X"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("id", response.data["errors"])

    def test_city_update_checks_duplicates(self):
        goa = City.objects.create(name="Panaji", state=get_state("GA", "Goa", "30"))
        response = self.admin.post(
            f"{API}/admin/catalog/cities/update/",
            {"id": goa.id, "name": "Pune", "state_id": get_state().id},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_same_city_name_allowed_in_another_state(self):
        goa = get_state("GA", "Goa", "30")
        ok = self.admin.post(f"{API}/admin/catalog/cities/create/", {"name": "Pune", "state_id": goa.id}, format="json")
        self.assertEqual(ok.status_code, 201)
        duplicate = self.admin.post(
            f"{API}/admin/catalog/cities/create/", {"name": "pune", "state_id": get_state().id}, format="json"
        )
        self.assertEqual(duplicate.status_code, 400)

    def test_seed_command_is_safe_to_run_twice(self):
        from django.core.management import call_command

        call_command("seed_catalog", stdout=StringIO())
        count = Category.objects.count()
        call_command("seed_catalog", stdout=StringIO())
        self.assertEqual(Category.objects.count(), count)
        self.assertTrue(Category.objects.filter(name="Catering").exists())


# ===========================================================================
# 11. Audit log API
# ===========================================================================

class AuditLogTests(BaseTest):
    def test_admin_filters_audit_logs(self):
        admin = client_for(make_admin())
        admin.post(f"{API}/admin/catalog/categories/create/", {"name": "Band"}, format="json")
        admin.post(f"{API}/admin/catalog/event-types/create/", {"name": "Birthday"}, format="json")

        response = admin.post(f"{API}/admin/audit-logs/search/", {"action": "category.create"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["actor_email"], "admin@test.com")


# ===========================================================================
# Runner
# ===========================================================================

def run():
    from django.test.runner import DiscoverRunner

    import logging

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
    print(f"BATCH 1 RESULT: {result.testsRun - failed}/{result.testsRun} passed")
    print("ALL TESTS PASSED" if failed == 0 else f"{failed} TEST(S) FAILED - paste this output back")
    print("=" * 60)
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    run()
