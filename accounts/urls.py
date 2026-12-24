"""
Accounts URLs. Mounted under /api/v1/ in config/urls.py.
No ids in URLs: APIs that work on one record take {"id": ...} in the body.

#A = admin   #S = supplier   #C = customer
"""
from django.urls import path

from . import views

urlpatterns = [
    # ---- Public: registration (send OTP -> verify OTP -> register) ---------
    path("auth/register/otp/send/", views.RegisterOTPSendAPIView.as_view(), name="auth-register-otp-send"),  # S C
    path("auth/register/otp/verify/", views.RegisterOTPVerifyAPIView.as_view(), name="auth-register-otp-verify"),  # S C
    path("auth/register/", views.RegisterAPIView.as_view(), name="auth-register"),  # S C  (one sign-up for everyone)

    # ---- #A #S #C: login and tokens ---------------------------------------
    path("auth/login/", views.LoginAPIView.as_view(), name="auth-login"),
    path("auth/token/refresh/", views.TokenRefreshAPIView.as_view(), name="auth-token-refresh"),
    path("auth/logout/", views.LogoutAPIView.as_view(), name="auth-logout"),

    # ---- #A #S #C: my account ---------------------------------------------
    path("auth/me/", views.MeAPIView.as_view(), name="auth-me"),
    path("auth/me/photo/upload/", views.MyPhotoUploadAPIView.as_view(), name="auth-me-photo-upload"),
    path("auth/me/photo/delete/", views.MyPhotoDeleteAPIView.as_view(), name="auth-me-photo-delete"),
    path("auth/password/change/", views.ChangePasswordAPIView.as_view(), name="auth-password-change"),
    path("auth/otp/send/", views.SendVerificationOTPAPIView.as_view(), name="auth-otp-send"),
    path("auth/otp/verify/", views.VerifyOTPAPIView.as_view(), name="auth-otp-verify"),

    # ---- #A #S #C: forgot password (public) -------------------------------
    path("auth/password/forgot/", views.ForgotPasswordAPIView.as_view(), name="auth-password-forgot"),

    # ---- Self-service account deactivation & 7-day soft deletion (email OTP) ----
    path("account/deactivate/otp/send/", views.AccountDeactivateOTPSendAPIView.as_view(), name="account-deactivate-otp-send"),
    path("account/deactivate/confirm/", views.AccountDeactivateConfirmAPIView.as_view(), name="account-deactivate-confirm"),
    path("account/delete/otp/send/", views.AccountDeleteOTPSendAPIView.as_view(), name="account-delete-otp-send"),
    path("account/delete/confirm/", views.AccountDeleteConfirmAPIView.as_view(), name="account-delete-confirm"),
    path("account/activate/otp/send/", views.AccountActivateOTPSendAPIView.as_view(), name="account-activate-otp-send"),
    path("account/activate/", views.AccountActivateAPIView.as_view(), name="account-activate"),
    path("auth/password/reset/", views.ResetPasswordAPIView.as_view(), name="auth-password-reset"),

    # ---- #C customer -------------------------------------------------------
    path("customer/profile/", views.CustomerProfileAPIView.as_view(), name="customer-profile"),

    # ---- #S supplier (POST = a customer applies to become a supplier) -------
    path("supplier/profile/", views.SupplierProfileAPIView.as_view(), name="supplier-profile"),
    path("supplier/kyc-documents/", views.SupplierDocumentListAPIView.as_view(), name="supplier-kyc-documents"),
    path("supplier/kyc-documents/upload/", views.SupplierDocumentUploadAPIView.as_view(), name="supplier-kyc-document-upload"),
    path("supplier/kyc-documents/delete/", views.SupplierDocumentDeleteAPIView.as_view(), name="supplier-kyc-document-delete"),
    path("supplier/kyc/verify-bank/", views.SupplierVerifyBankAPIView.as_view(), name="supplier-kyc-verify-bank"),

    # ---- #A admin: suppliers (id goes in the JSON body) ---------------------
    path("admin/suppliers/search/", views.AdminSupplierSearchAPIView.as_view(), name="admin-supplier-search"),
    path("admin/suppliers/detail/", views.AdminSupplierDetailAPIView.as_view(), name="admin-supplier-detail"),
    path("admin/suppliers/approve/", views.AdminSupplierApproveAPIView.as_view(), name="admin-supplier-approve"),
    path("admin/suppliers/reject/", views.AdminSupplierRejectAPIView.as_view(), name="admin-supplier-reject"),
    path("admin/suppliers/block/", views.AdminSupplierBlockAPIView.as_view(), name="admin-supplier-block"),

    # ---- #A admin: users (id goes in the JSON body) -------------------------
    path("admin/users/search/", views.AdminUserSearchAPIView.as_view(), name="admin-user-search"),
    path("admin/users/detail/", views.AdminUserDetailAPIView.as_view(), name="admin-user-detail"),
    path("admin/users/block/", views.AdminUserBlockAPIView.as_view(), name="admin-user-block"),
    path("admin/users/unblock/", views.AdminUserUnblockAPIView.as_view(), name="admin-user-unblock"),
]
