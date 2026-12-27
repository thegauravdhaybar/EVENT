from django.conf import settings
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models

from locations.models import pincode_validator


class UserManager(BaseUserManager):
    def create_user(self, email, password=None, **extra_fields):
        if not email or not email.strip():
            raise ValueError("An email address is required.")

        email = self.normalize_email(email.strip()).lower()
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        """Used by `python manage.py createsuperuser`. Creates an ADMIN user."""
        extra_fields.setdefault("role", User.Role.ADMIN)
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_verified", True)
        return self.create_user(email, password, **extra_fields)


class User(AbstractUser):
    class Role(models.TextChoices):
        CUSTOMER = "CUSTOMER", "Customer"
        SUPPLIER = "SUPPLIER", "Supplier"
        ADMIN = "ADMIN", "Admin"

    username = None
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=20, blank=True)
    role = models.CharField(
        max_length=8,
        choices=Role.choices,
        default=Role.CUSTOMER,
    )
    # True after the user confirms the OTP sent to their email.
    is_verified = models.BooleanField(default=False)
    # Self-service deactivation / 7-day soft-delete timestamps.
    deactivated_at = models.DateTimeField(null=True, blank=True)
    deletion_scheduled_at = models.DateTimeField(null=True, blank=True)
    # Saved as "profile/user<id>.<jpg|png|webp>". Only the path is in MySQL.
    photo = models.FileField(upload_to="profile/", max_length=255, null=True, blank=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = UserManager()

    def __str__(self):
        return self.email


class CustomerProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="customer_profile",
    )
    full_name = models.CharField(max_length=150, blank=True)
    city = models.ForeignKey(
        "locations.City", on_delete=models.SET_NULL, null=True, blank=True, related_name="customer_profiles"
    )
    address = models.TextField(blank=True)
    pincode = models.CharField(max_length=6, blank=True, validators=[pincode_validator])
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.full_name or self.user.email


class SupplierProfile(models.Model):
    class ApprovalStatus(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        BLOCKED = "BLOCKED", "Blocked"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="supplier_profile",
    )
    business_name = models.CharField(max_length=150)
    owner_name = models.CharField(max_length=150, blank=True)
    # Required in the API. Null only for old rows whose text city did not match the master.
    city = models.ForeignKey(
        "locations.City", on_delete=models.PROTECT, null=True, blank=True, related_name="supplier_profiles"
    )
    address = models.TextField(blank=True)
    pincode = models.CharField(max_length=6, blank=True, validators=[pincode_validator])
    about = models.TextField(blank=True)
    approval_status = models.CharField(
        max_length=8,
        choices=ApprovalStatus.choices,
        default=ApprovalStatus.PENDING,
        db_index=True,
    )
    # Admin's reason for the last reject / block, shown to the supplier.
    status_reason = models.TextField(blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_suppliers",
    )
    aadhaar_number = models.CharField(max_length=20, blank=True)
    visiting_card_details = models.CharField(max_length=255, blank=True)
    shop_act_license_number = models.CharField(max_length=100, blank=True)
    google_map_url = models.URLField(max_length=500, blank=True)
    instagram_url = models.URLField(max_length=500, blank=True)
    facebook_url = models.URLField(max_length=500, blank=True)
    youtube_url = models.URLField(max_length=500, blank=True)
    website_url = models.URLField(max_length=500, blank=True)
    # List of {"category": "...", "details": "..."} for one or more businesses.
    business_details = models.JSONField(default=list, blank=True)
    # True when supplier has multiple businesses (shown as a package); False for a single business.
    is_package = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.business_name

    @property
    def is_approved(self):
        return self.approval_status == self.ApprovalStatus.APPROVED


def kyc_upload_path(document, filename):
    """Each supplier gets its own folder: kyc/supplier12/<filename>"""
    return f"kyc/supplier{document.supplier_id}/{filename}"


class SupplierDocument(models.Model):
    """KYC file of a supplier. The file lives in the private S3 bucket."""

    class DocumentType(models.TextChoices):
        AADHAAR_CARD = "AADHAAR_CARD", "Aadhaar Card"
        VISITING_CARD = "VISITING_CARD", "Visiting Card"
        SHOP_ACT_LICENSE = "SHOP_ACT_LICENSE", "Shop Act License"
        ID_PROOF = "ID_PROOF", "ID proof"
        BUSINESS_PROOF = "BUSINESS_PROOF", "Business proof"
        ADDRESS_PROOF = "ADDRESS_PROOF", "Address proof"
        OTHER = "OTHER", "Other"

    supplier = models.ForeignKey(
        SupplierProfile,
        on_delete=models.CASCADE,
        related_name="documents",
    )
    document_type = models.CharField(max_length=20, choices=DocumentType.choices)
    # Saved as "kyc/supplier<id>/<type>_<random>.<ext>". Only the path is in MySQL.
    file = models.FileField(upload_to=kyc_upload_path, max_length=255)
    original_name = models.CharField(max_length=255, blank=True)
    content_type = models.CharField(max_length=100)
    size_bytes = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.supplier} - {self.document_type}"


class OTPChallenge(models.Model):
    """
    One OTP sent to an email. Only hashes are stored, so a database leak does
    not reveal live codes or tokens.

    REGISTER: sent BEFORE the account exists, so user is empty and email is the key.
      send -> verify (gives a one-time register token) -> register (uses the token,
      then user is filled in with the new account).
    VERIFY_ACCOUNT / RESET_PASSWORD: for an existing user (user and email both set).
    """

    class Purpose(models.TextChoices):
        REGISTER = "REGISTER", "Register"
        VERIFY_ACCOUNT = "VERIFY_ACCOUNT", "Verify account"
        RESET_PASSWORD = "RESET_PASSWORD", "Reset password"
        DEACTIVATE_ACCOUNT = "DEACTIVATE_ACCOUNT", "Deactivate account"
        DELETE_ACCOUNT = "DELETE_ACCOUNT", "Delete account"
        ACTIVATE_ACCOUNT = "ACTIVATE_ACCOUNT", "Activate account"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="otp_challenges",
    )
    email = models.EmailField(max_length=254, blank=True, db_index=True)
    purpose = models.CharField(max_length=20, choices=Purpose.choices)
    code_hash = models.CharField(max_length=128)
    # REGISTER only: set when the code is verified; emptied when the token is used.
    token_hash = models.CharField(max_length=128, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    is_used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["user", "purpose", "is_used"]),
            models.Index(fields=["email", "purpose", "is_used"]),
        ]

    def __str__(self):
        return f"{self.email or self.user} - {self.purpose}"
