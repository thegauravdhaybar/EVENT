"""Payment URLs. No ids in URLs."""
from django.urls import path

from . import views

urlpatterns = [
    # ----- #S supplier -----
    path("supplier/payments/create-order/", views.CreateOrderAPIView.as_view()),
    path("supplier/payments/verify/", views.VerifyPaymentAPIView.as_view()),
    path("supplier/payments/search/", views.MyPaymentSearchAPIView.as_view()),
    path("supplier/payments/invoice/", views.MyInvoiceAPIView.as_view()),
    # ----- #A admin -----
    path("admin/payments/search/", views.AdminPaymentSearchAPIView.as_view()),
    path("admin/payments/detail/", views.AdminPaymentDetailAPIView.as_view()),
    # ----- Razorpay (server to server) -----
    path("payments/razorpay/webhook/", views.RazorpayWebhookAPIView.as_view()),
]
