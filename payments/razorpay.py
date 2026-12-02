"""
Razorpay provider code. Everything that talks to Razorpay is in this file, so
another gateway can be added by writing a file like this one.

Uses only the Python standard library (no extra package).
Docs: https://razorpay.com/docs/api/orders/ and
      https://razorpay.com/docs/payments/server-integration/python/payment-gateway/build-integration/
"""
import base64
import hashlib
import hmac
import json
import logging
import urllib.error
import urllib.request

from django.conf import settings
from rest_framework.exceptions import APIException

logger = logging.getLogger(__name__)

API_URL = "https://api.razorpay.com/v1"


class PaymentsNotConfigured(APIException):
    status_code = 503
    default_detail = "Online payment is not available right now. Please contact support."


class RazorpayError(APIException):
    status_code = 502
    default_detail = "The payment service did not answer. Please try again."


def is_configured():
    return bool(settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET)


def create_order(*, amount_paise, currency, receipt, notes):
    """Create an order on Razorpay. Returns its JSON, e.g. {"id": "order_xxx", "amount": 49900, ...}."""
    if not is_configured():
        raise PaymentsNotConfigured()

    body = json.dumps({"amount": amount_paise, "currency": currency, "receipt": receipt, "notes": notes}).encode()
    auth = base64.b64encode(f"{settings.RAZORPAY_KEY_ID}:{settings.RAZORPAY_KEY_SECRET}".encode()).decode()
    request = urllib.request.Request(
        f"{API_URL}/orders",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Basic {auth}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        logger.error("Razorpay create order failed: %s %s", exc.code, exc.read()[:500])
        raise RazorpayError()
    except (urllib.error.URLError, TimeoutError) as exc:
        logger.error("Razorpay not reachable: %s", exc)
        raise RazorpayError()


def _hmac_sha256(secret, message):
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def check_payment_signature(order_id, payment_id, signature):
    """Signature the app gets from Razorpay checkout: HMAC(order_id|payment_id, key secret)."""
    if not settings.RAZORPAY_KEY_SECRET or not signature:
        return False
    expected = _hmac_sha256(settings.RAZORPAY_KEY_SECRET, f"{order_id}|{payment_id}".encode())
    return hmac.compare_digest(expected, signature)


def check_webhook_signature(raw_body, signature):
    """Header X-Razorpay-Signature: HMAC(raw request body, webhook secret)."""
    if not settings.RAZORPAY_WEBHOOK_SECRET or not signature:
        return False
    expected = _hmac_sha256(settings.RAZORPAY_WEBHOOK_SECRET, raw_body)
    return hmac.compare_digest(expected, signature)
