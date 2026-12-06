"""
Batch 9 tests: email OTP before registration.
  Sign-up order: auth/register/otp/send/ -> auth/register/otp/verify/ -> auth/register/<role>/
  1. happy path for customer and supplier (account starts verified, OTP row linked to the user)
  2. wrong / expired / reused codes and tokens, resend wait, attempt limit
  3. REGISTER_OTP_REQUIRED switch
  4. forgot password still works (and its OTP rows now carry the email)
  5. URL rules

Run from the project folder (where manage.py is):

    python scripts/test_batch_9.py

To run every batch one after another:   python scripts/test_all.py
"""
import os
import re
import sys
import unittest
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.core import mail  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.test import TestCase, override_settings  # noqa: E402
from django.urls import URLPattern, URLResolver, get_resolver  # noqa: E402
from django.utils import timezone  # noqa: E402
from rest_framework.permissions import AllowAny  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from accounts.models import CustomerProfile, OTPChallenge, User  # noqa: E402

API = "/api/v1"
PASSWORD = "Str0ng!Passw0rd"
REGISTER = OTPChallenge.Purpose.REGISTER


def last_code():
    return re.search(r"code is (\d+)", mail.outbox[-1].body).group(1)


class BaseTest(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()

    def send(self, email):
        return self.client.post(f"{API}/auth/register/otp/send/", {"email": email}, format="json")

    def verify(self, email, otp):
        return self.client.post(f"{API}/auth/register/otp/verify/", {"email": email, "otp": otp}, format="json")

    def register(self, email, token=None, **extra):
        body = {"email": email, "password": PASSWORD, **extra}
        if token is not None:
            body["otp_token"] = token
        return self.client.post(f"{API}/auth/register/", body, format="json")

    def token_for(self, email):
        self.assertEqual(self.send(email).status_code, 200)
        response = self.verify(email, last_code())
        self.assertEqual(response.status_code, 200, response.data)
        return response.data["otp_token"]

    def no_wait(self):
        """Pretend the resend wait has passed."""
        OTPChallenge.objects.update(created_at=timezone.now() - timedelta(minutes=5))


# ===========================================================================
# 1. Happy path
# ===========================================================================

class SignUpFlowTests(BaseTest):
    def test_send_verify_register_customer(self):
        sent = self.send("  Ravi@Test.com ")
        self.assertEqual(sent.status_code, 200, sent.data)
        self.assertEqual(sent.data["email"], "ravi@test.com")
        self.assertEqual(mail.outbox[-1].to, ["ravi@test.com"])
        self.assertEqual(mail.outbox[-1].subject, "Your sign-up code")
        challenge = OTPChallenge.objects.get()
        self.assertIsNone(challenge.user)  # no account yet
        self.assertEqual((challenge.email, challenge.purpose), ("ravi@test.com", REGISTER))

        verified = self.verify("ravi@test.com", last_code())
        self.assertEqual(verified.status_code, 200, verified.data)
        self.assertTrue(verified.data["otp_token"])
        self.assertIn("otp_token_expires_at", verified.data)

        response = self.register("ravi@test.com", verified.data["otp_token"], full_name="Ravi")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(response.data["is_verified"])
        user = User.objects.get(email="ravi@test.com")
        self.assertEqual(CustomerProfile.objects.get(user=user).full_name, "Ravi")
        challenge.refresh_from_db()
        self.assertEqual(challenge.user, user)  # linked after register
        self.assertEqual(challenge.token_hash, "")

    def test_future_supplier_signs_up_the_same_way(self):
        # Batch 10: one sign-up. Suppliers register as customers, then apply.
        token = self.token_for("studio@test.com")
        response = self.register("studio@test.com", token)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["role"], "CUSTOMER")
        self.assertTrue(response.data["is_verified"])

    def test_new_user_can_log_in(self):
        self.register("asha@test.com", self.token_for("asha@test.com"))
        login = self.client.post(f"{API}/auth/login/", {"email": "asha@test.com", "password": PASSWORD}, format="json")
        self.assertEqual(login.status_code, 200)

    def test_only_hashes_are_stored(self):
        self.send("hash@test.com")
        code = last_code()
        token = self.verify("hash@test.com", code).data["otp_token"]
        challenge = OTPChallenge.objects.get()
        self.assertNotIn(code, challenge.code_hash)
        self.assertNotIn(token, challenge.token_hash)


# ===========================================================================
# 2. Wrong, expired, reused
# ===========================================================================

class SignUpGuardTests(BaseTest):
    def test_existing_email_cannot_get_a_sign_up_code(self):
        User.objects.create_user(email="taken@test.com", password=PASSWORD)
        response = self.send("TAKEN@test.com")
        self.assertEqual(response.status_code, 400)
        self.assertIn("email", response.data["errors"])
        self.assertEqual(len(mail.outbox), 0)

    def test_register_without_token_is_refused(self):
        response = self.register("no-otp@test.com")
        self.assertEqual(response.status_code, 400)
        self.assertIn("otp_token", response.data["errors"])
        self.assertFalse(User.objects.filter(email="no-otp@test.com").exists())

    def test_wrong_code(self):
        self.send("w@test.com")
        response = self.verify("w@test.com", "000000" if last_code() != "000000" else "111111")
        self.assertEqual(response.status_code, 400)
        self.assertIn("otp", response.data["errors"])
        self.assertEqual(OTPChallenge.objects.get().attempts, 1)

    def test_code_of_another_email_does_not_work(self):
        self.send("a@test.com")
        code_a = last_code()
        self.send("b@test.com")
        if code_a == last_code():
            self.skipTest("both random codes are the same (1 in a million)")
        self.assertEqual(self.verify("b@test.com", code_a).status_code, 400)

    def test_too_many_attempts_locks_the_code(self):
        self.send("lock@test.com")
        code = last_code()
        OTPChallenge.objects.update(attempts=5)
        response = self.verify("lock@test.com", code)
        self.assertEqual(response.status_code, 400)
        self.assertIn("Too many", str(response.data["errors"]["otp"]))

    def test_expired_code(self):
        self.send("old@test.com")
        OTPChallenge.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.verify("old@test.com", last_code()).status_code, 400)

    def test_resend_wait_and_new_code_replaces_old(self):
        self.send("re@test.com")
        first = last_code()
        self.assertEqual(self.send("re@test.com").status_code, 400)  # too soon
        self.no_wait()
        self.assertEqual(self.send("re@test.com").status_code, 200)
        if first != last_code():
            self.assertEqual(self.verify("re@test.com", first).status_code, 400)
        self.assertEqual(self.verify("re@test.com", last_code()).status_code, 200)

    def test_token_works_once(self):
        token = self.token_for("once@test.com")
        self.assertEqual(self.register("once@test.com", token).status_code, 201)
        User.objects.filter(email="once@test.com").delete()
        again = self.register("once@test.com", token)
        self.assertEqual(again.status_code, 400)
        self.assertIn("otp_token", again.data["errors"])

    def test_token_is_tied_to_its_email(self):
        token = self.token_for("owner@test.com")
        response = self.register("other@test.com", token)
        self.assertEqual(response.status_code, 400)
        self.assertIn("otp_token", response.data["errors"])

    @override_settings(REGISTER_TOKEN_MINUTES=30)
    def test_old_token_expires(self):
        token = self.token_for("late@test.com")
        OTPChallenge.objects.update(verified_at=timezone.now() - timedelta(minutes=31))
        self.assertEqual(self.register("late@test.com", token).status_code, 400)

    def test_failed_register_keeps_the_token(self):
        token = self.token_for("weak@test.com")
        weak = self.client.post(
            f"{API}/auth/register/",
            {"email": "weak@test.com", "password": "12345678", "otp_token": token}, format="json",
        )
        self.assertEqual(weak.status_code, 400)
        self.assertEqual(self.register("weak@test.com", token).status_code, 201)  # can retry


# ===========================================================================
# 3. Switch
# ===========================================================================

@override_settings(REGISTER_OTP_REQUIRED=False)
class OptionalOTPTests(BaseTest):
    def test_register_without_otp_when_switched_off(self):
        response = self.register("plain@test.com")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertFalse(response.data["is_verified"])  # verify later with auth/otp/send + verify

    def test_token_still_verifies_the_account(self):
        response = self.register("both@test.com", self.token_for("both@test.com"))
        self.assertTrue(response.data["is_verified"])

    def test_bad_token_is_still_refused(self):
        response = self.register("bad@test.com", "not-a-token")
        self.assertEqual(response.status_code, 400)


# ===========================================================================
# 4. Forgot password and the old account OTP still work
# ===========================================================================

class ExistingOTPTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(email="meera@test.com", password=PASSWORD)

    def test_forgot_and_reset_password(self):
        self.client.post(f"{API}/auth/password/forgot/", {"email": "meera@test.com"}, format="json")
        challenge = OTPChallenge.objects.get(purpose=OTPChallenge.Purpose.RESET_PASSWORD)
        self.assertEqual((challenge.user, challenge.email), (self.user, "meera@test.com"))
        response = self.client.post(
            f"{API}/auth/password/reset/",
            {"email": "meera@test.com", "otp": last_code(), "new_password": "N3w!Passw0rd#"}, format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("N3w!Passw0rd#"))

    def test_sign_up_code_cannot_reset_a_password(self):
        self.send("new@test.com")
        response = self.client.post(
            f"{API}/auth/password/reset/",
            {"email": "meera@test.com", "otp": last_code(), "new_password": "N3w!Passw0rd#"}, format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_verify_account_for_logged_in_user(self):
        login = self.client.post(f"{API}/auth/login/", {"email": "meera@test.com", "password": PASSWORD}, format="json")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")
        self.assertEqual(self.client.post(f"{API}/auth/otp/send/", {}, format="json").status_code, 200)
        response = self.client.post(f"{API}/auth/otp/verify/", {"otp": last_code()}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["user"]["is_verified"])


# ===========================================================================
# 5. URL rules
# ===========================================================================

class UrlRuleTests(TestCase):
    def test_two_new_public_urls(self):
        found = {}

        def walk(patterns, prefix=""):
            for pattern in patterns:
                if isinstance(pattern, URLResolver):
                    walk(pattern.url_patterns, prefix + str(pattern.pattern))
                elif isinstance(pattern, URLPattern):
                    found[prefix + str(pattern.pattern)] = getattr(pattern.callback, "view_class", None)

        walk(get_resolver().url_patterns)
        for url in ("api/v1/auth/register/otp/send/", "api/v1/auth/register/otp/verify/"):
            self.assertIn(url, found)
            self.assertIn(AllowAny, found[url].permission_classes)
            self.assertEqual(found[url].throttle_scope, "auth_otp")


# ===========================================================================
# Runner
# ===========================================================================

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
    print(f"BATCH 9 RESULT: {result.testsRun - failed}/{result.testsRun} passed")
    print("ALL TESTS PASSED" if failed == 0 else f"{failed} TEST(S) FAILED - paste this output back")
    print("=" * 60)
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    run()
