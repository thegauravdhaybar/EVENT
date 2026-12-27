"""
Plain serializers (no ModelSerializer).

- "...InputSerializer"  checks what the app sends.
- "...Serializer"       shapes what the API sends back.
"""
from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import RegexValidator
from rest_framework import serializers

from common.storage.s3 import file_url
from locations.models import City
from locations.services import LocationFilterInputSerializer, check_pincode

from .models import SupplierDocument, SupplierProfile, User

phone_validator = RegexValidator(
    regex=r"^\+?[0-9]{7,15}$",
    message="Enter a valid phone number, e.g. +919876543210.",
)


def check_password_strength(password, user=None):
    try:
        password_validation.validate_password(password, user=user)
    except DjangoValidationError as exc:
        raise serializers.ValidationError(list(exc.messages))
    return password


class PasswordField(serializers.CharField):
    """Write-only password field that keeps spaces exactly as typed."""

    def __init__(self, **kwargs):
        kwargs.setdefault("write_only", True)
        kwargs.setdefault("trim_whitespace", False)
        kwargs.setdefault("max_length", 128)
        super().__init__(**kwargs)


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

class UserSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    email = serializers.EmailField(read_only=True)
    phone = serializers.CharField(read_only=True)
    first_name = serializers.CharField(read_only=True)
    last_name = serializers.CharField(read_only=True)
    # CUSTOMER, SUPPLIER or ADMIN. A SUPPLIER is also a customer (can switch view).
    role = serializers.CharField(read_only=True)
    is_customer = serializers.SerializerMethodField()
    is_supplier = serializers.SerializerMethodField()
    # null = never applied, else PENDING / APPROVED / REJECTED / BLOCKED.
    supplier_status = serializers.SerializerMethodField()
    is_verified = serializers.BooleanField(read_only=True)
    photo = serializers.SerializerMethodField()
    photo_url = serializers.SerializerMethodField()
    date_joined = serializers.DateTimeField(read_only=True)

    def get_is_customer(self, user):
        return user.role in (User.Role.CUSTOMER, User.Role.SUPPLIER)

    def get_is_supplier(self, user):
        return user.role == User.Role.SUPPLIER

    def get_supplier_status(self, user):
        try:
            return user.supplier_profile.approval_status  # select_related("supplier_profile") in lists
        except SupplierProfile.DoesNotExist:
            return None

    def get_photo(self, user):
        # Stored path, e.g. "profile/user12.jpg", or null.
        return user.photo.name or None

    def get_photo_url(self, user):
        # Temporary link made now; it is never saved in the database.
        return file_url(user.photo, self.context.get("request"))


class LocationOutputMixin(serializers.Serializer):
    """city / state come from the location master. Empty when no city is set."""

    city = serializers.CharField(source="city.name", read_only=True, default="")
    city_id = serializers.IntegerField(read_only=True)
    state = serializers.CharField(source="city.state.name", read_only=True, default="")
    state_id = serializers.IntegerField(source="city.state_id", read_only=True, default=None)
    state_code = serializers.CharField(source="city.state.code", read_only=True, default="")
    pincode = serializers.CharField(read_only=True)


class CustomerProfileSerializer(LocationOutputMixin, serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    email = serializers.EmailField(source="user.email", read_only=True)
    phone = serializers.CharField(source="user.phone", read_only=True)
    photo = serializers.SerializerMethodField()
    photo_url = serializers.SerializerMethodField()
    full_name = serializers.CharField(read_only=True)
    address = serializers.CharField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)

    def get_photo(self, profile):
        return profile.user.photo.name or None

    def get_photo_url(self, profile):
        return file_url(profile.user.photo, self.context.get("request"))


class SupplierProfileSerializer(LocationOutputMixin, serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    email = serializers.EmailField(source="user.email", read_only=True)
    phone = serializers.CharField(source="user.phone", read_only=True)
    photo = serializers.SerializerMethodField()
    photo_url = serializers.SerializerMethodField()
    business_name = serializers.CharField(read_only=True)
    owner_name = serializers.CharField(read_only=True)
    address = serializers.CharField(read_only=True)
    about = serializers.CharField(read_only=True)
    approval_status = serializers.CharField(read_only=True)
    aadhaar_number = serializers.CharField(read_only=True)
    visiting_card_details = serializers.CharField(read_only=True)
    shop_act_license_number = serializers.CharField(read_only=True)
    google_map_url = serializers.URLField(read_only=True)
    instagram_url = serializers.URLField(read_only=True)
    facebook_url = serializers.URLField(read_only=True)
    youtube_url = serializers.URLField(read_only=True)
    website_url = serializers.URLField(read_only=True)
    business_details = serializers.JSONField(read_only=True)
    is_package = serializers.BooleanField(read_only=True)
    status_reason = serializers.CharField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)

    def get_photo(self, profile):
        return profile.user.photo.name or None

    def get_photo_url(self, profile):
        return file_url(profile.user.photo, self.context.get("request"))


class SupplierDocumentSerializer(serializers.Serializer):
    """file = stored path, file_url = temporary link (a few minutes, never saved)."""

    id = serializers.IntegerField(read_only=True)
    document_type = serializers.CharField(read_only=True)
    original_name = serializers.CharField(read_only=True)
    content_type = serializers.CharField(read_only=True)
    size_bytes = serializers.IntegerField(read_only=True)
    file = serializers.CharField(source="file.name", read_only=True)
    file_url = serializers.SerializerMethodField()
    created_at = serializers.DateTimeField(read_only=True)

    def get_file_url(self, document):
        return file_url(document.file, self.context.get("request"))


class AdminUserSerializer(UserSerializer):
    is_active = serializers.BooleanField(read_only=True)
    last_login = serializers.DateTimeField(read_only=True)


class AdminSupplierListSerializer(LocationOutputMixin, serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    user_id = serializers.IntegerField(read_only=True)
    email = serializers.EmailField(source="user.email", read_only=True)
    phone = serializers.CharField(source="user.phone", read_only=True)
    is_user_active = serializers.BooleanField(source="user.is_active", read_only=True)
    business_name = serializers.CharField(read_only=True)
    approval_status = serializers.CharField(read_only=True)
    bank_verified = serializers.BooleanField(read_only=True)
    bank_registered_name = serializers.CharField(read_only=True)
    bank_ifsc = serializers.CharField(read_only=True)
    bank_last4 = serializers.CharField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)


class AdminSupplierDetailSerializer(SupplierProfileSerializer):
    user_id = serializers.IntegerField(read_only=True)
    is_user_active = serializers.BooleanField(source="user.is_active", read_only=True)
    reviewed_at = serializers.DateTimeField(read_only=True)
    reviewed_by_email = serializers.EmailField(source="reviewed_by.email", read_only=True, default=None)
    documents = SupplierDocumentSerializer(many=True, read_only=True)


# ---------------------------------------------------------------------------
# Input: registration and login
# ---------------------------------------------------------------------------

def new_account_email(value):
    email = value.strip().lower()
    if User.objects.filter(email=email).exists():
        raise serializers.ValidationError("An account with this email already exists.")
    return email


class RegisterOTPSendInputSerializer(serializers.Serializer):
    """Sign-up step 1: {"email"}"""

    email = serializers.EmailField(max_length=254)

    def validate_email(self, value):
        return new_account_email(value)


class RegisterOTPVerifyInputSerializer(serializers.Serializer):
    """Sign-up step 2: {"email", "otp"}"""

    email = serializers.EmailField(max_length=254)
    otp = serializers.RegexField(regex=r"^[0-9]{4,8}$", max_length=8)

    def validate_email(self, value):
        return new_account_email(value)


class RegisterInputSerializer(serializers.Serializer):
    """Sign-up step 3. otp_token comes from step 2 (required when REGISTER_OTP_REQUIRED=true)."""

    email = serializers.EmailField(max_length=254)
    password = PasswordField()
    otp_token = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    phone = serializers.CharField(
        max_length=20, required=False, allow_blank=True, validators=[phone_validator]
    )
    full_name = serializers.CharField(max_length=150, required=False, allow_blank=True)

    def validate_email(self, value):
        return new_account_email(value)

    def validate(self, attrs):
        user = User(email=attrs["email"], phone=attrs.get("phone", ""))
        try:
            check_password_strength(attrs["password"], user=user)
        except serializers.ValidationError as exc:
            raise serializers.ValidationError({"password": exc.detail})
        return attrs


class LoginInputSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = PasswordField()

    def validate_email(self, value):
        return value.strip().lower()


class RefreshInputSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class LogoutInputSerializer(serializers.Serializer):
    refresh = serializers.CharField()


# ---------------------------------------------------------------------------
# Input: my account
# ---------------------------------------------------------------------------

class MeUpdateInputSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    phone = serializers.CharField(
        max_length=20, required=False, allow_blank=True, validators=[phone_validator]
    )


class ChangePasswordInputSerializer(serializers.Serializer):
    old_password = PasswordField()
    new_password = PasswordField()

    def validate(self, attrs):
        user = self.context["request"].user
        if not user.check_password(attrs["old_password"]):
            raise serializers.ValidationError({"old_password": ["Old password is wrong."]})
        if attrs["old_password"] == attrs["new_password"]:
            raise serializers.ValidationError(
                {"new_password": ["New password must be different from the old one."]}
            )
        try:
            check_password_strength(attrs["new_password"], user=user)
        except serializers.ValidationError as exc:
            raise serializers.ValidationError({"new_password": exc.detail})
        return attrs


class OTPVerifyInputSerializer(serializers.Serializer):
    otp = serializers.RegexField(regex=r"^[0-9]{4,8}$", max_length=8)


class ForgotPasswordInputSerializer(serializers.Serializer):
    email = serializers.EmailField()


class ResetPasswordInputSerializer(serializers.Serializer):
    email = serializers.EmailField()
    otp = serializers.RegexField(regex=r"^[0-9]{4,8}$", max_length=8)
    new_password = PasswordField()


# ---------------------------------------------------------------------------
# Input: profiles
# ---------------------------------------------------------------------------

class ProfileLocationInputMixin(serializers.Serializer):
    """
    city_id comes from the state -> city dropdowns (catalog APIs). The pincode
    is checked against the city. validated_data gets "city" (a City) instead of city_id.
    Pass the profile as the serializer instance on PATCH so a lone pincode is
    checked against the saved city.
    """

    def validate_city_id(self, value):
        if value is None:
            return None
        city = City.objects.filter(pk=value, is_active=True).first()
        if city is None:
            raise serializers.ValidationError("Choose an active city.")
        return city

    def validate(self, attrs):
        if "city_id" in attrs:
            attrs["city"] = attrs.pop("city_id")
        if "pincode" in attrs or ("city" in attrs and self.instance is not None):
            pincode = attrs.get("pincode", getattr(self.instance, "pincode", ""))
            city = attrs["city"] if "city" in attrs else getattr(self.instance, "city", None)
            cleaned = check_pincode(pincode, city)
            if "pincode" in attrs:
                attrs["pincode"] = cleaned
        return attrs


class CustomerProfileInputSerializer(ProfileLocationInputMixin, serializers.Serializer):
    full_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    city_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    address = serializers.CharField(max_length=500, required=False, allow_blank=True)
    pincode = serializers.CharField(max_length=6, required=False, allow_blank=True)


class SupplierProfileInputSerializer(ProfileLocationInputMixin, serializers.Serializer):
    """Used for create (all required fields) and PATCH (partial=True)."""

    business_name = serializers.CharField(max_length=150)
    owner_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    city_id = serializers.IntegerField(min_value=1)
    address = serializers.CharField(max_length=500, required=False, allow_blank=True)
    pincode = serializers.CharField(max_length=6)
    about = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    google_map_url = serializers.URLField(max_length=500, required=False, allow_blank=True)
    instagram_url = serializers.URLField(max_length=500, required=False, allow_blank=True)
    facebook_url = serializers.URLField(max_length=500, required=False, allow_blank=True)
    youtube_url = serializers.URLField(max_length=500, required=False, allow_blank=True)
    website_url = serializers.URLField(max_length=500, required=False, allow_blank=True)
    aadhaar_number = serializers.CharField(max_length=20, required=False, allow_blank=True)
    visiting_card_details = serializers.CharField(max_length=255, required=False, allow_blank=True)
    shop_act_license_number = serializers.CharField(max_length=100, required=False, allow_blank=True)
    is_package = serializers.BooleanField(required=False, default=False)
    business_details = serializers.ListField(child=serializers.DictField(), required=False, default=list)


class FileUploadInputSerializer(serializers.Serializer):
    """Sent as multipart/form-data with one field: file."""

    file = serializers.FileField()


class IdInputSerializer(serializers.Serializer):
    """Every API that works on one record gets its id in the body: {"id": 12}"""

    id = serializers.IntegerField(min_value=1)


class SupplierDocumentInputSerializer(serializers.Serializer):
    """Sent as multipart/form-data: document_type + file."""

    document_type = serializers.ChoiceField(choices=SupplierDocument.DocumentType.choices)
    file = serializers.FileField()


# ---------------------------------------------------------------------------
# Input: admin
# ---------------------------------------------------------------------------

class OptionalReasonInputSerializer(IdInputSerializer):
    """{"id": 12, "reason": "optional text"} - approve supplier, unblock user."""

    reason = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")


class RequiredReasonInputSerializer(IdInputSerializer):
    """{"id": 12, "reason": "required text"} - reject / block."""

    reason = serializers.CharField(max_length=1000)


class AdminSupplierSearchInputSerializer(LocationFilterInputSerializer):
    approval_status = serializers.ChoiceField(
        choices=SupplierProfile.ApprovalStatus.choices, required=False
    )
    search = serializers.CharField(max_length=100, required=False, allow_blank=True)
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=20)


class AdminUserSearchInputSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=User.Role.choices, required=False)
    is_active = serializers.BooleanField(required=False, allow_null=True, default=None)
    search = serializers.CharField(max_length=100, required=False, allow_blank=True)
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=20)
