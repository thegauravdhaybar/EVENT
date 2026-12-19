import requests
from django.conf import settings
from rest_framework.exceptions import ValidationError


def verify_supplier_bank_account(supplier, *, account_number, ifsc, account_holder_name):
    """
    Verify a supplier's bank account via RazorpayX Penny-Drop (Fund Account Validation).
    Saves bank_verified, bank_registered_name, bank_ifsc, bank_last4, razorpay_validation_id.
    """
    key_id = getattr(settings, "RAZORPAYX_KEY_ID", "")
    key_secret = getattr(settings, "RAZORPAYX_KEY_SECRET", "")
    x_account_number = getattr(settings, "RAZORPAYX_ACCOUNT_NUMBER", "")
    if not key_id or not key_secret or not x_account_number:
        raise ValidationError({"non_field_errors": ["RazorpayX is not configured on the server."]})

    auth = (key_id, key_secret)
    base_url = "https://api.razorpay.com/v1"

    # 1. Create Contact
    contact_resp = requests.post(
        f"{base_url}/contacts",
        auth=auth,
        json={
            "name": account_holder_name or supplier.owner_name or supplier.business_name,
            "email": supplier.user.email,
            "contact": supplier.user.phone or "",
            "type": "vendor",
            "reference_id": f"supplier_{supplier.pk}",
        },
        timeout=15,
    )
    if not contact_resp.ok:
        raise ValidationError({"non_field_errors": [f"RazorpayX contact error: {contact_resp.text}"]})
    contact_id = contact_resp.json()["id"]

    # 2. Create Fund Account
    fa_resp = requests.post(
        f"{base_url}/fund_accounts",
        auth=auth,
        json={
            "contact_id": contact_id,
            "account_type": "bank_account",
            "bank_account": {
                "name": account_holder_name,
                "ifsc": ifsc.upper(),
                "account_number": account_number,
            },
        },
        timeout=15,
    )
    if not fa_resp.ok:
        raise ValidationError({"non_field_errors": [f"RazorpayX fund account error: {fa_resp.text}"]})
    fund_account_id = fa_resp.json()["id"]

    # 3. Validate Fund Account (Penny-Drop)
    val_resp = requests.post(
        f"{base_url}/fund_accounts/validations",
        auth=auth,
        json={
            "account_number": x_account_number,
            "fund_account": {"id": fund_account_id},
            "amount": 100,
            "currency": "INR",
            "notes": {"supplier_id": str(supplier.pk)},
        },
        timeout=20,
    )
    if not val_resp.ok:
        raise ValidationError({"non_field_errors": [f"RazorpayX validation error: {val_resp.text}"]})

    val_data = val_resp.json()
    results = val_data.get("results") or {}
    account_status = (results.get("account_status") or "").lower()
    registered_name = (results.get("registered_name") or "").strip()
    is_active = account_status == "active" or val_data.get("status") == "completed"

    supplier.bank_verified = is_active
    supplier.bank_registered_name = registered_name
    supplier.bank_ifsc = ifsc.upper()[:11]
    supplier.bank_last4 = account_number[-4:]
    supplier.razorpay_validation_id = val_data.get("id", "")
    supplier.save(update_fields=[
        "bank_verified", "bank_registered_name", "bank_ifsc", "bank_last4", "razorpay_validation_id", "updated_at",
    ])
    return {
        "bank_verified": supplier.bank_verified,
        "bank_registered_name": supplier.bank_registered_name,
        "bank_ifsc": supplier.bank_ifsc,
        "bank_last4": supplier.bank_last4,
        "razorpay_validation_id": supplier.razorpay_validation_id,
        "status": val_data.get("status"),
        "account_status": results.get("account_status"),
    }
