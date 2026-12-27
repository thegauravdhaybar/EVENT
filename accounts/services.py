"""
Business logic for accounts. Views stay small and call these functions.
"""
import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework_simplejwt.token_blacklist.models import (
    BlacklistedToken,
    OutstandingToken,
)
from rest_framework_simplejwt.tokens import RefreshToken

from .models import CustomerProfile, OTPChallenge, SupplierDocument, SupplierProfile, User


# ---------------------------------------------------------------------------
# Registration and login
# ---------------------------------------------------------------------------

@transaction.atomic
def register_user(*, email, password, phone="", full_name="", otp_token=""):
    """
    Create the user. Everyone signs up as a customer and gets a customer profile
    straight away; a customer becomes a supplier later with apply_as_supplier().
    With an otp_token (from auth/register/otp/verify/) the email is already proven:
    the account starts verified and the OTP row is linked to the new user.
    """
    challenge = use_register_token(email, otp_token) if otp_token else None
    if challenge is None and settings.REGISTER_OTP_REQUIRED:
        raise serializers.ValidationError({"otp_token": ["Verify your email with the OTP first."]})
    user = User.objects.create_user(
        email=email,
        password=password,
        phone=phone,
        role=User.Role.CUSTOMER,
        is_verified=challenge is not None,
    )
    if challenge is not None:
        challenge.user = user
        challenge.save(update_fields=["user", "updated_at"])
    # Every account is a customer account, suppliers included.
    CustomerProfile.objects.create(user=user, full_name=full_name)
    return user


@transaction.atomic
def apply_as_supplier(user, data):
    """
    Customer -> supplier. Creates the supplier profile (PENDING, admin reviews it)
    and labels the account SUPPLIER. The account keeps its customer profile and
    every customer API. Returns the new profile, or None if the user already has one.
    """
    user = User.objects.select_for_update().get(pk=user.pk)
    if SupplierProfile.objects.filter(user=user).exists():
        return None
    profile = SupplierProfile.objects.create(user=user, **data)
    if user.role != User.Role.SUPPLIER:
        user.role = User.Role.SUPPLIER
        user.save(update_fields=["role"])
    CustomerProfile.objects.get_or_create(user=user)
    return profile


def create_tokens_for_user(user):
    """Login tokens. The role is inside the token so apps can read it."""
    refresh = RefreshToken.for_user(user)
    refresh["role"] = user.role
    return {
        "access": str(refresh.access_token),
        "refresh": str(refresh),
    }


def logout_user(user, refresh_token):
    """Blacklist the refresh token so it can never be used again."""
    try:
        token = RefreshToken(refresh_token)
    except Exception:
        raise serializers.ValidationError({"refresh": ["Token is invalid or expired."]})

    if str(token.get("user_id")) != str(user.id):
        raise serializers.ValidationError({"refresh": ["This token does not belong to you."]})

    token.blacklist()


def logout_everywhere(user):
    """Blacklist every refresh token of the user (after a password change)."""
    for outstanding in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=outstanding)


def set_new_password(user, new_password):
    user.set_password(new_password)
    user.save(update_fields=["password"])
    logout_everywhere(user)


# ---------------------------------------------------------------------------
# OTP
# ---------------------------------------------------------------------------

def _generate_code():
    return "".join(secrets.choice("0123456789") for _ in range(settings.OTP_LENGTH))


def _deliver_otp(email, code, purpose):
    """
    Sends the OTP by email. In development (EMAIL_MODE=console) it is printed
    in the runserver terminal. Add an SMS provider here later.
    """
    subjects = {
        OTPChallenge.Purpose.RESET_PASSWORD: "Your password reset code",
        OTPChallenge.Purpose.REGISTER: "Your sign-up code",
    }
    message = (
        f"Your code is {code}. "
        f"It expires in {settings.OTP_EXPIRY_MINUTES} minutes. "
        "Do not share it with anyone."
    )
    send_mail(subjects.get(purpose, "Your verification code"), message, settings.DEFAULT_FROM_EMAIL, [email])


def _open_challenges(user, purpose, email):
    """Unused codes of a user, or (REGISTER, no account yet) of an email."""
    challenges = OTPChallenge.objects.filter(purpose=purpose, is_used=False)
    if user is not None:
        return challenges.filter(user=user)
    return challenges.filter(user__isnull=True, email=email)


def send_otp(user, purpose, *, email=None):
    """
    Create a new OTP and send it. Old codes stop working.
    user=None + email: before the account exists (REGISTER).
    """
    email = (email or user.email).strip().lower()
    latest = _open_challenges(user, purpose, email).order_by("-created_at").first()
    wait_until = None
    if latest:
        wait_until = latest.created_at + timedelta(seconds=settings.OTP_RESEND_SECONDS)
    if wait_until and timezone.now() < wait_until:
        raise serializers.ValidationError(
            {"otp": ["Please wait before asking for a new code."]}
        )

    _open_challenges(user, purpose, email).update(is_used=True)

    code = _generate_code()
    OTPChallenge.objects.create(
        user=user,
        email=email,
        purpose=purpose,
        code_hash=make_password(code),
        expires_at=timezone.now() + timedelta(minutes=settings.OTP_EXPIRY_MINUTES),
    )
    _deliver_otp(email, code, purpose)


def verify_otp(user, purpose, code, *, email=None):
    """
    Check the code. Returns the OTP row; raises a validation error when it is
    wrong or expired. user=None + email: before the account exists (REGISTER).
    """
    email = (email or (user.email if user else "")).strip().lower()
    # The wrong-attempt counter must be saved, so we decide inside the
    # transaction and raise the error only after it has been committed.
    with transaction.atomic():
        challenge = (
            _open_challenges(user, purpose, email).select_for_update()
            .order_by("-created_at")
            .first()
        )
        if challenge is None or challenge.expires_at < timezone.now():
            result = "invalid"
        elif challenge.attempts >= settings.OTP_MAX_ATTEMPTS:
            result = "locked"
        else:
            challenge.attempts += 1
            if check_password(code, challenge.code_hash):
                challenge.is_used = True
                result = "ok"
            else:
                result = "invalid"
            challenge.save(update_fields=["attempts", "is_used", "updated_at"])

    if result == "locked":
        raise serializers.ValidationError(
            {"otp": ["Too many wrong attempts. Please ask for a new code."]}
        )
    if result == "invalid":
        raise serializers.ValidationError({"otp": ["Invalid or expired code."]})
    return challenge


def verify_register_otp(email, code):
    """
    Sign-up step 2. Checks the code and returns (otp_token, expires_at).
    The token proves the email in step 3 (register). Only its hash is stored.
    """
    challenge = verify_otp(None, OTPChallenge.Purpose.REGISTER, code, email=email)
    token = secrets.token_urlsafe(32)
    challenge.token_hash = make_password(token)
    challenge.verified_at = timezone.now()
    challenge.save(update_fields=["token_hash", "verified_at", "updated_at"])
    return token, challenge.verified_at + timedelta(minutes=settings.REGISTER_TOKEN_MINUTES)


def use_register_token(email, token):
    """
    Sign-up step 3. Returns the verified OTP row for this email and token, and
    makes the token unusable. Raises a validation error when it is wrong or old.
    """
    email = email.strip().lower()
    oldest = timezone.now() - timedelta(minutes=settings.REGISTER_TOKEN_MINUTES)
    candidates = (
        OTPChallenge.objects.select_for_update()
        .filter(purpose=OTPChallenge.Purpose.REGISTER, email=email, user__isnull=True,
                verified_at__gte=oldest)
        .exclude(token_hash="")
        .order_by("-verified_at")[:3]
    )
    for challenge in candidates:
        if check_password(token, challenge.token_hash):
            challenge.token_hash = ""  # one use only
            challenge.save(update_fields=["token_hash", "updated_at"])
            return challenge
    raise serializers.ValidationError(
        {"otp_token": ["Email verification expired or not done. Please verify your email again."]}
    )


def mark_user_verified(user):
    user.is_verified = True
    user.save(update_fields=["is_verified"])


def find_active_user_by_email(email):
    return User.objects.filter(email=email.strip().lower(), is_active=True).first()


# ---------------------------------------------------------------------------
# Uploaded files (profile photo, KYC)
#
# We never trust the file name or the Content-Type sent by the app. We read
# the first bytes of the file ("magic bytes") to find the real type.
# ---------------------------------------------------------------------------

CONTENT_TYPES = {
    "pdf": "application/pdf",
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
}


def detect_file_type(uploaded_file):
    """Return "pdf", "jpg", "png", "webp" or None."""
    head = uploaded_file.read(16)
    uploaded_file.seek(0)

    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "webp"
    return None


def check_uploaded_file(uploaded_file, *, allowed_types, max_mb):
    """Raise a validation error for a wrong type or size. Returns the real type, e.g. "pdf"."""
    if uploaded_file.size > max_mb * 1024 * 1024:
        raise serializers.ValidationError({"file": [f"File is too big. Maximum size is {max_mb} MB."]})

    file_type = detect_file_type(uploaded_file)
    if file_type not in allowed_types:
        allowed = ", ".join(allowed_types).upper()
        raise serializers.ValidationError({"file": [f"File type not allowed. Allowed: {allowed}."]})
    return file_type


def set_profile_photo(user, uploaded_file):
    """Save the photo as profile/user<id>.<ext>. A new photo replaces the old one."""
    file_type = check_uploaded_file(
        uploaded_file,
        allowed_types=("jpg", "png", "webp"),
        max_mb=settings.PROFILE_PHOTO_MAX_MB,
    )
    new_name = f"user{user.id}.{file_type}"

    # Old photo with another extension (jpg -> png): remove the old file.
    if user.photo and user.photo.name != f"profile/{new_name}":
        user.photo.delete(save=False)

    user.photo.save(new_name, uploaded_file, save=True)


def remove_profile_photo(user):
    if user.photo:
        user.photo.delete(save=True)


def add_supplier_document(profile, *, document_type, uploaded_file):
    """Check the file and save it as kyc/supplier<id>/<type>_<random>.<ext>."""
    if profile.documents.count() >= settings.KYC_MAX_DOCUMENTS:
        raise serializers.ValidationError(
            {"file": [f"You can upload at most {settings.KYC_MAX_DOCUMENTS} documents."]}
        )

    file_type = check_uploaded_file(
        uploaded_file,
        allowed_types=("pdf", "jpg", "png"),
        max_mb=settings.KYC_MAX_UPLOAD_MB,
    )
    original_name = (uploaded_file.name or "")[:255]

    document = SupplierDocument(
        supplier=profile,
        document_type=document_type,
        original_name=original_name,
        content_type=CONTENT_TYPES[file_type],
        size_bytes=uploaded_file.size,
    )
    random_part = uuid.uuid4().hex[:8]
    # save=True stores the file first, then the database row.
    document.file.save(f"{document_type.lower()}_{random_part}.{file_type}", uploaded_file, save=True)
    return document


def delete_supplier_document(document):
    document.file.delete(save=False)
    document.delete()


# ---------------------------------------------------------------------------
# Admin: supplier approval and user blocking
# ---------------------------------------------------------------------------

def change_supplier_status(profile, *, new_status, admin_user, reason=""):
    """Approve / reject / block a supplier. Returns (before, after) for the audit log."""
    before = {"approval_status": profile.approval_status, "status_reason": profile.status_reason}

    profile.approval_status = new_status
    profile.status_reason = reason
    profile.reviewed_at = timezone.now()
    profile.reviewed_by = admin_user
    profile.save(update_fields=[
        "approval_status", "status_reason", "reviewed_at", "reviewed_by", "updated_at",
    ])

    if new_status == SupplierProfile.ApprovalStatus.APPROVED and profile.business_details:
        from decimal import Decimal
        from listings.models import Listing

        if not Listing.objects.filter(supplier=profile).exists():
            Category = Listing._meta.get_field("category").related_model
            first_cat_name = str(profile.business_details[0].get("category", "")).strip()
            cat = (
                Category.objects.filter(is_active=True, name__iexact=first_cat_name).first()
                or Category.objects.filter(is_active=True).first()
            )
            if cat is not None:
                total_price = sum(
                    (Decimal(str(item.get("price") or 0)) for item in profile.business_details),
                    Decimal("0.00"),
                )
                first_unit = profile.business_details[0].get("price_unit") or Listing.PriceUnit.PER_EVENT
                if first_unit not in dict(Listing.PriceUnit.choices):
                    first_unit = Listing.PriceUnit.PER_EVENT
                listing = Listing.objects.create(
                    supplier=profile,
                    category=cat,
                    title=profile.business_name,
                    description=profile.about or profile.business_name,
                    price=total_price,
                    price_unit=first_unit,
                    is_package=profile.is_package,
                    package_businesses=profile.business_details,
                    status=Listing.Status.APPROVED,
                    serves_all_cities=True,
                )
                if profile.city_id:
                    listing.cities.add(profile.city_id)

    after = {"approval_status": profile.approval_status, "status_reason": profile.status_reason}
    return before, after


def set_user_active(user, is_active):
    """Block (is_active=False) or unblock a user. Blocking logs them out everywhere."""
    user.is_active = is_active
    user.save(update_fields=["is_active"])
    if not is_active:
        logout_everywhere(user)
