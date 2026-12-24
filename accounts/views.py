"""
Accounts APIs.

Who can call each API:
    #A = admin   #S = supplier   #C = customer   (no tag = public)
"""
import math

from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.models import update_last_login
from django.utils import timezone
from django.db import IntegrityError
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer

from adminpanel.services import log_action
from notifications.services import notify, notify_admins
from common.permissions import IsAdmin, IsCustomer, IsSupplier
from locations.services import filter_by_location

from . import services
from .models import CustomerProfile, OTPChallenge, SupplierDocument, SupplierProfile, User
from .serializers import (
    AdminSupplierDetailSerializer,
    AdminSupplierListSerializer,
    AdminSupplierSearchInputSerializer,
    AdminUserSearchInputSerializer,
    AdminUserSerializer,
    ChangePasswordInputSerializer,
    CustomerProfileInputSerializer,
    CustomerProfileSerializer,
    FileUploadInputSerializer,
    ForgotPasswordInputSerializer,
    IdInputSerializer,
    LoginInputSerializer,
    LogoutInputSerializer,
    MeUpdateInputSerializer,
    OptionalReasonInputSerializer,
    OTPVerifyInputSerializer,
    RefreshInputSerializer,
    RegisterInputSerializer,
    RegisterOTPSendInputSerializer,
    RegisterOTPVerifyInputSerializer,
    RequiredReasonInputSerializer,
    ResetPasswordInputSerializer,
    SupplierDocumentInputSerializer,
    SupplierDocumentSerializer,
    SupplierProfileInputSerializer,
    SupplierProfileSerializer,
    UserSerializer,
    check_password_strength,
)


# ===========================================================================
# Registration (public)
# ===========================================================================

class RegisterOTPSendAPIView(APIView):
    """
    #S #C  POST /api/v1/auth/register/otp/send/  {"email"}
    Sign-up step 1: emails a code BEFORE the account exists. 400 if the email is already registered.
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "auth_otp"

    def post(self, request):
        serializer = RegisterOTPSendInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]
        services.send_otp(None, OTPChallenge.Purpose.REGISTER, email=email)
        return Response({
            "message": "A code has been sent to your email.",
            "email": email,
            "expires_in_seconds": settings.OTP_EXPIRY_MINUTES * 60,
            "resend_after_seconds": settings.OTP_RESEND_SECONDS,
        })


class RegisterOTPVerifyAPIView(APIView):
    """
    #S #C  POST /api/v1/auth/register/otp/verify/  {"email", "otp"}
    Sign-up step 2: -> {"otp_token", "otp_token_expires_at"}. Send otp_token to register (step 3).
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "auth_otp"

    def post(self, request):
        serializer = RegisterOTPVerifyInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        token, expires_at = services.verify_register_otp(data["email"], data["otp"])
        return Response({
            "message": "Email verified. Now finish the sign-up.",
            "email": data["email"],
            "otp_token": token,
            "otp_token_expires_at": expires_at,
        })


class RegisterAPIView(APIView):
    """
    #C #S  POST /api/v1/auth/register/  {"email", "password", "otp_token", "phone", "full_name"}
    Sign-up step 3 -> a verified account. There is one sign-up for everyone: the
    account starts as a customer. To sell, the user then applies as a supplier
    with POST supplier/profile/ (the account is labeled SUPPLIER and keeps all
    customer features).
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "auth_register"

    def post(self, request):
        serializer = RegisterInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = services.register_user(**serializer.validated_data)
        return Response(UserSerializer(user, context={"request": request}).data, status=status.HTTP_201_CREATED)


# ===========================================================================
# Login, refresh, logout  (#A #S #C - everyone)
# ===========================================================================

class LoginAPIView(APIView):
    """#A #S #C  POST /api/v1/auth/login/  -> access + refresh tokens."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "auth_login"

    def post(self, request):
        serializer = LoginInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = authenticate(
            request,
            email=serializer.validated_data["email"],
            password=serializer.validated_data["password"],
        )
        if user is None:
            candidate = User.objects.filter(email=serializer.validated_data["email"].strip().lower()).first()
            if (
                candidate is not None
                and candidate.check_password(serializer.validated_data["password"])
                and (candidate.deactivated_at is not None or candidate.deletion_scheduled_at is not None)
            ):
                if candidate.deletion_scheduled_at is not None and candidate.deletion_scheduled_at <= timezone.now():
                    return Response(
                        {"message": "This account has been permanently deleted.", "errors": {}},
                        status=status.HTTP_401_UNAUTHORIZED,
                    )
                return Response(
                    {
                        "message": "Your account is deactivated. If you want to activate it, click on the Activate button.",
                        "code": "account_deactivated",
                        "deletion_scheduled_at": candidate.deletion_scheduled_at,
                        "errors": {},
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )
            else:
                # Same message for wrong email, wrong password and blocked user.
                return Response(
                    {"message": "Invalid email or password.", "errors": {}},
                    status=status.HTTP_401_UNAUTHORIZED,
                )

        update_last_login(None, user)
        tokens = services.create_tokens_for_user(user)
        return Response({**tokens, "user": UserSerializer(user, context={"request": request}).data})


class TokenRefreshAPIView(APIView):
    """#A #S #C  POST /api/v1/auth/token/refresh/  -> new access + refresh."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "auth_refresh"

    def get_authenticate_header(self, request):
        # Lets DRF answer 401 (not 403) when the refresh token is bad.
        return 'Bearer realm="api"'

    def post(self, request):
        RefreshInputSerializer(data=request.data).is_valid(raise_exception=True)

        serializer = TokenRefreshSerializer(data=request.data)
        try:
            serializer.is_valid(raise_exception=True)
        except TokenError as exc:
            raise InvalidToken(exc.args[0])
        return Response(serializer.validated_data)


class LogoutAPIView(APIView):
    """#A #S #C  POST /api/v1/auth/logout/  -> the refresh token stops working."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = LogoutInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        services.logout_user(request.user, serializer.validated_data["refresh"])
        return Response({"message": "Logged out."})


# ===========================================================================
# My account  (#A #S #C - everyone who is logged in)
# ===========================================================================

class MeAPIView(APIView):
    """
    #A #S #C  GET   /api/v1/auth/me/  -> my account
    #A #S #C  PATCH /api/v1/auth/me/  -> change first_name, last_name, phone
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user, context={"request": request}).data)

    def patch(self, request):
        serializer = MeUpdateInputSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)

        user = request.user
        changes = serializer.validated_data
        for field, value in changes.items():
            setattr(user, field, value)
        if changes:
            user.save(update_fields=list(changes))

        return Response(UserSerializer(user, context={"request": request}).data)


class ChangePasswordAPIView(APIView):
    """#A #S #C  POST /api/v1/auth/password/change/  -> logs out other devices."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "auth_password"

    def post(self, request):
        serializer = ChangePasswordInputSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)

        services.set_new_password(request.user, serializer.validated_data["new_password"])
        return Response({"message": "Password changed. Please log in again."})


class MyPhotoUploadAPIView(APIView):
    """
    #A #S #C  POST /api/v1/auth/me/photo/upload/
              multipart/form-data: file (JPG, PNG, WEBP)
              Saved in S3 as profile/user<id>.<ext>. Returns my account with photo_key + photo_url.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = FileUploadInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        services.set_profile_photo(request.user, serializer.validated_data["file"])
        return Response(UserSerializer(request.user, context={"request": request}).data)


class MyPhotoDeleteAPIView(APIView):
    """#A #S #C  POST /api/v1/auth/me/photo/delete/  -> removes my photo."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        services.remove_profile_photo(request.user)
        return Response(UserSerializer(request.user, context={"request": request}).data)


class SendVerificationOTPAPIView(APIView):
    """#A #S #C  POST /api/v1/auth/otp/send/  -> emails a code to verify my account."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "auth_otp"

    def post(self, request):
        if request.user.is_verified:
            return Response({"message": "Your account is already verified."})

        services.send_otp(request.user, OTPChallenge.Purpose.VERIFY_ACCOUNT)
        return Response({"message": "A code has been sent to your email."})


class VerifyOTPAPIView(APIView):
    """#A #S #C  POST /api/v1/auth/otp/verify/  -> marks my account verified."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "auth_otp"

    def post(self, request):
        serializer = OTPVerifyInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        services.verify_otp(
            request.user,
            OTPChallenge.Purpose.VERIFY_ACCOUNT,
            serializer.validated_data["otp"],
        )
        services.mark_user_verified(request.user)
        return Response({"message": "Account verified.", "user": UserSerializer(request.user, context={"request": request}).data})


# ===========================================================================
# Forgot password (public)
# ===========================================================================

class ForgotPasswordAPIView(APIView):
    """#A #S #C  POST /api/v1/auth/password/forgot/  -> emails a reset code."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "auth_password"

    def post(self, request):
        serializer = ForgotPasswordInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = services.find_active_user_by_email(serializer.validated_data["email"])
        if user is not None:
            try:
                services.send_otp(user, OTPChallenge.Purpose.RESET_PASSWORD)
            except Exception:
                pass  # Same answer either way, so nobody can test which emails exist.

        return Response({"message": "If this email is registered, a reset code has been sent."})


class ResetPasswordAPIView(APIView):
    """#A #S #C  POST /api/v1/auth/password/reset/  -> set a new password with the code."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "auth_password"

    def post(self, request):
        serializer = ResetPasswordInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        user = services.find_active_user_by_email(data["email"])
        if user is None:
            return Response(
                {"message": "Invalid or expired code.", "errors": {"otp": ["Invalid or expired code."]}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        services.verify_otp(user, OTPChallenge.Purpose.RESET_PASSWORD, data["otp"])

        # Check the new password strength only after the code is right.
        try:
            check_password_strength(data["new_password"], user=user)
        except serializers.ValidationError as exc:
            raise serializers.ValidationError({"new_password": exc.detail})

        services.set_new_password(user, data["new_password"])
        return Response({"message": "Password reset. Please log in."})


# ===========================================================================
# Customer profile  (#C)
# ===========================================================================

class CustomerProfileAPIView(APIView):
    """
    #C  GET   /api/v1/customer/profile/  -> my profile
    #C  PATCH /api/v1/customer/profile/  -> update full_name, city_id, address, pincode
    """

    permission_classes = [IsCustomer]

    def get_profile(self, request):
        profile, _ = CustomerProfile.objects.select_related("user", "city__state").get_or_create(
            user=request.user
        )
        return profile

    def get(self, request):
        return Response(CustomerProfileSerializer(self.get_profile(request), context={"request": request}).data)

    def patch(self, request):
        profile = self.get_profile(request)
        serializer = CustomerProfileInputSerializer(profile, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)

        changes = serializer.validated_data
        for field, value in changes.items():
            setattr(profile, field, value)
        if changes:
            profile.save(update_fields=[*changes, "updated_at"])

        return Response(CustomerProfileSerializer(profile, context={"request": request}).data)


# ===========================================================================
# Supplier profile  (#S)
# ===========================================================================

class SupplierProfileAPIView(APIView):
    """
    #S  GET   /api/v1/supplier/profile/  -> my business profile
    #C #S POST /api/v1/supplier/profile/  -> APPLY as a supplier, once (status PENDING):
              business_name, city_id, pincode required. A customer may call it: the
              account becomes SUPPLIER and keeps every customer API. The answer also
              has "user" and "tokens" (new access + refresh with the new role).
    #S  PATCH /api/v1/supplier/profile/  -> update it
    approval_status is changed only by admin. When a REJECTED supplier edits
    the profile, it goes back to PENDING so admin reviews it again.
    """

    permission_classes = [IsSupplier]

    def get_permissions(self):
        # Applying (POST) is open to customers; reading and editing need the SUPPLIER label.
        if self.request.method == "POST":
            return [IsCustomer()]
        return super().get_permissions()

    def get_profile(self, request):
        return (
            SupplierProfile.objects.select_related("user", "city__state")
            .filter(user=request.user)
            .first()
        )

    def not_found(self):
        return Response(
            {"message": "Supplier profile does not exist. Create it first.", "errors": {}},
            status=status.HTTP_404_NOT_FOUND,
        )

    def get(self, request):
        profile = self.get_profile(request)
        if profile is None:
            return self.not_found()
        return Response(SupplierProfileSerializer(profile, context={"request": request}).data)

    def post(self, request):
        serializer = SupplierProfileInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            profile = services.apply_as_supplier(request.user, serializer.validated_data)
        except IntegrityError:  # Two create requests at the same moment.
            profile = None
        if profile is None:
            return Response(
                {"message": "Your supplier profile already exists.", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )

        user = User.objects.select_related("supplier_profile").get(pk=request.user.pk)
        notify_admins(
            kind="supplier.applied",
            title=f"New supplier application: {profile.business_name}"[:150],
            body=f"{user.email} applied to become a supplier. Review the profile and KYC documents.",
            data={"supplier_id": profile.pk},
        )
        data = SupplierProfileSerializer(profile, context={"request": request}).data
        # The account is now labeled SUPPLIER. New tokens carry the new role.
        data["user"] = UserSerializer(user, context={"request": request}).data
        data["tokens"] = services.create_tokens_for_user(user)
        return Response(data, status=status.HTTP_201_CREATED)

    def patch(self, request):
        profile = self.get_profile(request)
        if profile is None:
            return self.not_found()

        serializer = SupplierProfileInputSerializer(profile, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)

        changes = dict(serializer.validated_data)
        if changes and profile.approval_status == SupplierProfile.ApprovalStatus.REJECTED:
            changes["approval_status"] = SupplierProfile.ApprovalStatus.PENDING

        for field, value in changes.items():
            setattr(profile, field, value)
        if changes:
            profile.save(update_fields=[*changes, "updated_at"])

        return Response(SupplierProfileSerializer(profile, context={"request": request}).data)


class SupplierDocumentListAPIView(APIView):
    """#S  GET /api/v1/supplier/kyc-documents/  -> my KYC files with file_key + file_url."""

    permission_classes = [IsSupplier]

    def get(self, request):
        profile = get_object_or_404(SupplierProfile, user=request.user)
        return Response(SupplierDocumentSerializer(profile.documents.all(), many=True, context={"request": request}).data)


class SupplierDocumentUploadAPIView(APIView):
    """
    #S  POST /api/v1/supplier/kyc-documents/upload/
        multipart/form-data: document_type + file (PDF, JPG, PNG)
    """

    permission_classes = [IsSupplier]

    def post(self, request):
        profile = get_object_or_404(SupplierProfile, user=request.user)
        if profile.approval_status == SupplierProfile.ApprovalStatus.BLOCKED:
            return Response(
                {"message": "Your account is blocked. Contact support.", "errors": {}},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = SupplierDocumentInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        document = services.add_supplier_document(
            profile,
            document_type=serializer.validated_data["document_type"],
            uploaded_file=serializer.validated_data["file"],
        )
        return Response(SupplierDocumentSerializer(document, context={"request": request}).data, status=status.HTTP_201_CREATED)


class SupplierDocumentDeleteAPIView(APIView):
    """#S  POST /api/v1/supplier/kyc-documents/delete/  body: {"id": 5}  (not after approval)"""

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # Filtering by the logged in supplier stops access to other suppliers' files.
        document = get_object_or_404(
            SupplierDocument.objects.select_related("supplier"),
            pk=serializer.validated_data["id"],
            supplier__user=request.user,
        )
        if document.supplier.approval_status == SupplierProfile.ApprovalStatus.APPROVED:
            return Response(
                {"message": "Documents cannot be removed after approval.", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )

        services.delete_supplier_document(document)
        return Response({"message": "Document deleted."})


# ===========================================================================
# Admin: suppliers  (#A)
# ===========================================================================

class AdminSupplierSearchAPIView(APIView):
    """#A  POST /api/v1/admin/suppliers/search/  -> supplier list with filters + paging."""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = AdminSupplierSearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data

        suppliers = SupplierProfile.objects.select_related("user", "city__state").order_by("-created_at")
        if filters.get("approval_status"):
            suppliers = suppliers.filter(approval_status=filters["approval_status"])
        suppliers = filter_by_location(suppliers, filters, "city")
        if filters.get("search"):
            text = filters["search"]
            suppliers = suppliers.filter(
                Q(business_name__icontains=text)
                | Q(owner_name__icontains=text)
                | Q(user__email__icontains=text)
                | Q(user__phone__icontains=text)
            )

        page, page_size = filters["page"], filters["page_size"]
        total = suppliers.count()
        start = (page - 1) * page_size
        return Response({
            "count": total,
            "page": page,
            "page_size": page_size,
            "total_pages": math.ceil(total / page_size),
            "results": AdminSupplierListSerializer(suppliers[start:start + page_size], many=True).data,
        })


class AdminSupplierDetailAPIView(APIView):
    """#A  POST /api/v1/admin/suppliers/detail/  body: {"id": 3}  -> profile + KYC files."""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        profile = get_object_or_404(
            SupplierProfile.objects.select_related("user", "reviewed_by").prefetch_related("documents"),
            pk=serializer.validated_data["id"],
        )
        return Response(AdminSupplierDetailSerializer(profile, context={"request": request}).data)


class AdminSupplierStatusAPIView(APIView):
    """
    Shared code for approve / reject / block. Each subclass sets:
      new_status        the status to set
      allowed_from      statuses it may change from
      input_serializer  OptionalReasonInputSerializer or RequiredReasonInputSerializer
    """

    permission_classes = [IsAdmin]
    new_status = None
    allowed_from = ()
    input_serializer = OptionalReasonInputSerializer
    action = ""

    def post(self, request):
        serializer = self.input_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        profile = get_object_or_404(SupplierProfile.objects.select_related("user"), pk=data["id"])
        if profile.approval_status not in self.allowed_from:
            return Response(
                {
                    "message": f"Cannot {self.action} a supplier whose status is {profile.approval_status}.",
                    "errors": {},
                },
                status=status.HTTP_409_CONFLICT,
            )

        before, after = services.change_supplier_status(
            profile, new_status=self.new_status, admin_user=request.user, reason=data["reason"]
        )
        log_action(
            request, action=f"supplier.{self.action}", target=profile,
            before=before, after=after, reason=data["reason"],
        )
        messages = {
            "APPROVED": ("Your account is approved", "You can now buy a plan and publish listings."),
            "REJECTED": ("Your account was not approved", f"Reason: {data['reason']}. Update your details and KYC."),
            "BLOCKED": ("Your account is blocked", f"Reason: {data['reason']}. Contact support."),
        }
        title, body = messages[self.new_status]
        notify(profile.user, kind=f"supplier.{self.action}", title=title, body=body, data={"supplier_id": profile.pk})
        return Response(AdminSupplierDetailSerializer(profile, context={"request": request}).data)


class AdminSupplierApproveAPIView(AdminSupplierStatusAPIView):
    """#A  POST /api/v1/admin/suppliers/approve/  body: {"id": 3, "reason": "optional"}"""

    new_status = SupplierProfile.ApprovalStatus.APPROVED
    allowed_from = ("PENDING", "REJECTED", "BLOCKED")
    input_serializer = OptionalReasonInputSerializer
    action = "approve"


class AdminSupplierRejectAPIView(AdminSupplierStatusAPIView):
    """#A  POST /api/v1/admin/suppliers/reject/  body: {"id": 3, "reason": "required"}"""

    new_status = SupplierProfile.ApprovalStatus.REJECTED
    allowed_from = ("PENDING",)
    input_serializer = RequiredReasonInputSerializer
    action = "reject"


class AdminSupplierBlockAPIView(AdminSupplierStatusAPIView):
    """#A  POST /api/v1/admin/suppliers/block/  body: {"id": 3, "reason": "required"}"""

    new_status = SupplierProfile.ApprovalStatus.BLOCKED
    allowed_from = ("PENDING", "APPROVED", "REJECTED")
    input_serializer = RequiredReasonInputSerializer
    action = "block"


# ===========================================================================
# Admin: users  (#A)
# ===========================================================================

class AdminUserSearchAPIView(APIView):
    """#A  POST /api/v1/admin/users/search/  -> customers, suppliers, admins with filters + paging."""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = AdminUserSearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data

        users = User.objects.select_related("supplier_profile").order_by("-date_joined")
        if filters.get("role"):
            users = users.filter(role=filters["role"])
        if filters.get("is_active") is not None:
            users = users.filter(is_active=filters["is_active"])
        if filters.get("search"):
            text = filters["search"]
            users = users.filter(
                Q(email__icontains=text)
                | Q(phone__icontains=text)
                | Q(first_name__icontains=text)
                | Q(last_name__icontains=text)
            )

        page, page_size = filters["page"], filters["page_size"]
        total = users.count()
        start = (page - 1) * page_size
        return Response({
            "count": total,
            "page": page,
            "page_size": page_size,
            "total_pages": math.ceil(total / page_size),
            "results": AdminUserSerializer(users[start:start + page_size], many=True, context={"request": request}).data,
        })


class AdminUserDetailAPIView(APIView):
    """#A  POST /api/v1/admin/users/detail/  body: {"id": 7}"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = get_object_or_404(User, pk=serializer.validated_data["id"])
        return Response(AdminUserSerializer(user, context={"request": request}).data)


class AdminUserBlockAPIView(APIView):
    """
    #A  POST /api/v1/admin/users/block/  body: {"id": 7, "reason": "required"}
    The user cannot log in any more and is logged out on every device.
    """

    permission_classes = [IsAdmin]
    block = True
    input_serializer = RequiredReasonInputSerializer

    def post(self, request):
        serializer = self.input_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        user = get_object_or_404(User, pk=data["id"])
        if user.pk == request.user.pk:
            return Response(
                {"message": "You cannot block or unblock yourself.", "errors": {}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if user.is_superuser:
            return Response(
                {"message": "A superuser cannot be blocked from the API.", "errors": {}},
                status=status.HTTP_403_FORBIDDEN,
            )
        if user.is_active != self.block:
            word = "blocked" if self.block else "active"
            return Response(
                {"message": f"User is already {word}.", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )

        services.set_user_active(user, is_active=not self.block)
        log_action(
            request,
            action="user.block" if self.block else "user.unblock",
            target=user,
            before={"is_active": self.block},
            after={"is_active": not self.block},
            reason=data["reason"],
        )
        return Response(AdminUserSerializer(user, context={"request": request}).data)


class AdminUserUnblockAPIView(AdminUserBlockAPIView):
    """#A  POST /api/v1/admin/users/unblock/  body: {"id": 7, "reason": "optional"}"""

    block = False
    input_serializer = OptionalReasonInputSerializer


class SupplierVerifyBankAPIView(APIView):
    """#S POST /api/v1/supplier/kyc/verify-bank/ {"account_number", "ifsc", "account_holder_name"}"""

    permission_classes = [IsSupplier]

    def post(self, request):
        from .bank_verification import verify_supplier_bank_account

        account_number = (request.data.get("account_number") or "").strip()
        ifsc = (request.data.get("ifsc") or "").strip()
        account_holder_name = (request.data.get("account_holder_name") or "").strip()
        if not account_number or not ifsc:
            return Response(
                {"message": "account_number and ifsc are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        supplier = get_object_or_404(SupplierProfile.objects.select_related("user"), user=request.user)
        result = verify_supplier_bank_account(
            supplier,
            account_number=account_number,
            ifsc=ifsc,
            account_holder_name=account_holder_name,
        )
        return Response(result, status=status.HTTP_200_OK)


# ===========================================================================
# Self-service account deactivation & 7-day soft deletion (email OTP)
# ===========================================================================


class AccountDeactivateOTPSendAPIView(APIView):
    """POST /api/v1/account/deactivate/otp/send/ -> emails an OTP to confirm deactivation."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "auth_otp"

    def post(self, request):
        services.send_otp(request.user, OTPChallenge.Purpose.DEACTIVATE_ACCOUNT)
        return Response({"message": "A deactivation code has been sent to your email."})


class AccountDeactivateConfirmAPIView(APIView):
    """POST /api/v1/account/deactivate/confirm/ {"otp"} -> deactivates account until next login."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "auth_otp"

    def post(self, request):
        serializer = OTPVerifyInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        services.verify_otp(
            request.user,
            OTPChallenge.Purpose.DEACTIVATE_ACCOUNT,
            serializer.validated_data["otp"],
        )
        request.user.deactivated_at = timezone.now()
        request.user.save(update_fields=["deactivated_at"])
        services.set_user_active(request.user, False)
        return Response({"message": "Your account has been deactivated. Log in anytime to reactivate it."})


class AccountDeleteOTPSendAPIView(APIView):
    """POST /api/v1/account/delete/otp/send/ -> emails an OTP to confirm 7-day soft deletion."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "auth_otp"

    def post(self, request):
        services.send_otp(request.user, OTPChallenge.Purpose.DELETE_ACCOUNT)
        return Response({"message": "A deletion confirmation code has been sent to your email."})


class AccountDeleteConfirmAPIView(APIView):
    """POST /api/v1/account/delete/confirm/ {"otp"} -> schedules account deletion in 7 days."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "auth_otp"

    def post(self, request):
        from datetime import timedelta

        serializer = OTPVerifyInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        services.verify_otp(
            request.user,
            OTPChallenge.Purpose.DELETE_ACCOUNT,
            serializer.validated_data["otp"],
        )
        scheduled_at = timezone.now() + timedelta(days=7)
        request.user.deletion_scheduled_at = scheduled_at
        request.user.save(update_fields=["deletion_scheduled_at"])
        services.set_user_active(request.user, False)
        return Response(
            {
                "message": "Your account is scheduled for deletion in 7 days. Log in before then to cancel.",
                "deletion_scheduled_at": scheduled_at,
            }
        )


class AccountActivateOTPSendAPIView(APIView):
    """POST /api/v1/account/activate/otp/send/ {"email", "password"} -> sends an OTP to reactivate."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "auth_otp"

    def post(self, request):
        serializer = LoginInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data["email"].strip().lower()
        password = serializer.validated_data["password"]
        candidate = User.objects.filter(email=email).first()

        if (
            candidate is None
            or not candidate.check_password(password)
            or (candidate.deactivated_at is None and candidate.deletion_scheduled_at is None)
        ):
            return Response(
                {"message": "Invalid email or password.", "errors": {}},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if candidate.deletion_scheduled_at is not None and candidate.deletion_scheduled_at <= timezone.now():
            return Response(
                {"message": "This account has been permanently deleted.", "errors": {}},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        services.send_otp(candidate, OTPChallenge.Purpose.ACTIVATE_ACCOUNT)
        return Response({"message": "An activation code has been sent to your email."})


class AccountActivateAPIView(APIView):
    """POST /api/v1/account/activate/ {"email", "password", "otp"} -> verifies OTP, reactivates, and logs in."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "auth_login"

    def post(self, request):
        login_serializer = LoginInputSerializer(data=request.data)
        login_serializer.is_valid(raise_exception=True)
        otp_serializer = OTPVerifyInputSerializer(data=request.data)
        otp_serializer.is_valid(raise_exception=True)

        email = login_serializer.validated_data["email"].strip().lower()
        password = login_serializer.validated_data["password"]
        candidate = User.objects.filter(email=email).first()

        if (
            candidate is None
            or not candidate.check_password(password)
            or (candidate.deactivated_at is None and candidate.deletion_scheduled_at is None)
        ):
            return Response(
                {"message": "Invalid email or password.", "errors": {}},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if candidate.deletion_scheduled_at is not None and candidate.deletion_scheduled_at <= timezone.now():
            return Response(
                {"message": "This account has been permanently deleted.", "errors": {}},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        services.verify_otp(
            candidate,
            OTPChallenge.Purpose.ACTIVATE_ACCOUNT,
            otp_serializer.validated_data["otp"],
        )

        candidate.is_active = True
        candidate.deactivated_at = None
        candidate.deletion_scheduled_at = None
        candidate.save(update_fields=["is_active", "deactivated_at", "deletion_scheduled_at"])

        update_last_login(None, candidate)
        tokens = services.create_tokens_for_user(candidate)
        return Response({**tokens, "user": UserSerializer(candidate, context={"request": request}).data})
