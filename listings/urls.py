"""
Listing URLs. Mounted under /api/v1/ in config/urls.py.
No ids in URLs: send {"id": ...} in the JSON body (listing_id as a form field for uploads).

#A = admin   #S = supplier   #C = customer
"""
from django.urls import path

from . import views

urlpatterns = [
    # ---- #S supplier: my listings -------------------------------------------
    path("supplier/listings/search/", views.MyListingSearchAPIView.as_view(), name="supplier-listing-search"),
    path("supplier/listings/create/", views.MyListingCreateAPIView.as_view(), name="supplier-listing-create"),
    path("supplier/listings/detail/", views.MyListingDetailAPIView.as_view(), name="supplier-listing-detail"),
    path("supplier/listings/update/", views.MyListingUpdateAPIView.as_view(), name="supplier-listing-update"),
    path("supplier/listings/delete/", views.MyListingDeleteAPIView.as_view(), name="supplier-listing-delete"),
    path("supplier/listings/submit/", views.MyListingSubmitAPIView.as_view(), name="supplier-listing-submit"),
    path("supplier/listings/pause/", views.MyListingPauseAPIView.as_view(), name="supplier-listing-pause"),
    path("supplier/listings/resume/", views.MyListingResumeAPIView.as_view(), name="supplier-listing-resume"),

    # ---- #S supplier: photos and videos -------------------------------------
    path("supplier/listings/media/upload/", views.MyMediaUploadAPIView.as_view(), name="supplier-media-upload"),
    path("supplier/listings/media/delete/", views.MyMediaDeleteAPIView.as_view(), name="supplier-media-delete"),
    path("supplier/listings/media/set-cover/", views.MyMediaSetCoverAPIView.as_view(), name="supplier-media-set-cover"),
    path("supplier/listings/media/reorder/", views.MyMediaReorderAPIView.as_view(), name="supplier-media-reorder"),

    # ---- #A admin -------------------------------------------------------------
    path("admin/listings/search/", views.AdminListingSearchAPIView.as_view(), name="admin-listing-search"),
    path("admin/listings/detail/", views.AdminListingDetailAPIView.as_view(), name="admin-listing-detail"),
    path("admin/listings/approve/", views.AdminListingApproveAPIView.as_view(), name="admin-listing-approve"),
    path("admin/listings/reject/", views.AdminListingRejectAPIView.as_view(), name="admin-listing-reject"),

    # ---- #C customer browse (public) ----------------------------------------
    path("browse/categories/", views.BrowseCategoryListAPIView.as_view(), name="browse-categories"),
    path("browse/listings/search/", views.BrowseListingSearchAPIView.as_view(), name="browse-listing-search"),
    path("browse/listings/detail/", views.BrowseListingDetailAPIView.as_view(), name="browse-listing-detail"),
]
