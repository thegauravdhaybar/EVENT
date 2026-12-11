"""
Catalog URLs (categories, event types, venue types). Mounted under /api/v1/ in config/urls.py.
The location URLs (states, cities, pincodes) are in locations/urls.py.

#A = admin   #S = supplier   #C = customer
"""
from django.urls import path

from . import views

urlpatterns = [
    # ---- Public (#S #C) ----------------------------------------------------
    path("catalog/categories/", views.CategoryListAPIView.as_view(), name="catalog-categories"),
    path("catalog/event-types/", views.EventTypeListAPIView.as_view(), name="catalog-event-types"),
    path("catalog/venue-types/", views.VenueTypeListAPIView.as_view(), name="catalog-venue-types"),

    # ---- #A admin (id goes in the JSON body) -------------------------------
    path("admin/catalog/categories/", views.AdminCategoryListAPIView.as_view(), name="admin-categories"),
    path("admin/catalog/categories/create/", views.AdminCategoryCreateAPIView.as_view(), name="admin-category-create"),
    path("admin/catalog/categories/detail/", views.AdminCategoryDetailAPIView.as_view(), name="admin-category-detail"),
    path("admin/catalog/categories/update/", views.AdminCategoryUpdateAPIView.as_view(), name="admin-category-update"),
    path("admin/catalog/categories/delete/", views.AdminCategoryDeleteAPIView.as_view(), name="admin-category-delete"),

    path("admin/catalog/event-types/", views.AdminEventTypeListAPIView.as_view(), name="admin-event-types"),
    path("admin/catalog/event-types/create/", views.AdminEventTypeCreateAPIView.as_view(), name="admin-event-type-create"),
    path("admin/catalog/event-types/detail/", views.AdminEventTypeDetailAPIView.as_view(), name="admin-event-type-detail"),
    path("admin/catalog/event-types/update/", views.AdminEventTypeUpdateAPIView.as_view(), name="admin-event-type-update"),
    path("admin/catalog/event-types/delete/", views.AdminEventTypeDeleteAPIView.as_view(), name="admin-event-type-delete"),

    path("admin/catalog/venue-types/", views.AdminVenueTypeListAPIView.as_view(), name="admin-venue-types"),
    path("admin/catalog/venue-types/create/", views.AdminVenueTypeCreateAPIView.as_view(), name="admin-venue-type-create"),
    path("admin/catalog/venue-types/detail/", views.AdminVenueTypeDetailAPIView.as_view(), name="admin-venue-type-detail"),
    path("admin/catalog/venue-types/update/", views.AdminVenueTypeUpdateAPIView.as_view(), name="admin-venue-type-update"),
    path("admin/catalog/venue-types/delete/", views.AdminVenueTypeDeleteAPIView.as_view(), name="admin-venue-type-delete"),
]
