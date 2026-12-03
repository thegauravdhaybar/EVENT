"""Review URLs. Mounted under /api/v1/ in config/urls.py."""
from django.urls import path

from . import views

urlpatterns = [
    # ---- #C customer -------------------------------------------------------
    path("customer/reviews/create/", views.MyReviewCreateAPIView.as_view()),
    path("customer/reviews/search/", views.MyReviewSearchAPIView.as_view()),
    # ---- #S supplier -------------------------------------------------------
    path("supplier/reviews/search/", views.SupplierReviewSearchAPIView.as_view()),
    path("supplier/reviews/reply/", views.SupplierReviewReplyAPIView.as_view()),
    # ---- #A admin ----------------------------------------------------------
    path("admin/reviews/search/", views.AdminReviewSearchAPIView.as_view()),
    path("admin/reviews/hide/", views.AdminReviewHideAPIView.as_view()),
    # ---- public ------------------------------------------------------------
    path("browse/reviews/search/", views.BrowseReviewSearchAPIView.as_view()),
]
