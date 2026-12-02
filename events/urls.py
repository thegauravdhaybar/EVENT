"""
Catalog URLs. Mounted under /api/v1/ in config/urls.py.

#A = admin   #S = supplier   #C = customer
"""
from django.urls import path

from . import views

urlpatterns = [
    # ---- Public (#S #C) ----------------------------------------------------
    path("catalog/categories/", views.CategoryListAPIView.as_view(), name="catalog-categories"),
    path("catalog/event-types/", views.EventTypeListAPIView.as_view(), name="catalog-event-types"),
    path("catalog/cities/", views.CityListAPIView.as_view(), name="catalog-cities"),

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

    path("admin/catalog/cities/", views.AdminCityListAPIView.as_view(), name="admin-cities"),
    path("admin/catalog/cities/create/", views.AdminCityCreateAPIView.as_view(), name="admin-city-create"),
    path("admin/catalog/cities/detail/", views.AdminCityDetailAPIView.as_view(), name="admin-city-detail"),
    path("admin/catalog/cities/update/", views.AdminCityUpdateAPIView.as_view(), name="admin-city-update"),
    path("admin/catalog/cities/delete/", views.AdminCityDeleteAPIView.as_view(), name="admin-city-delete"),
]
