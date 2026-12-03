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
    path("catalog/states/", views.StateListAPIView.as_view(), name="catalog-states"),
    path("catalog/cities/search/", views.CitySearchAPIView.as_view(), name="catalog-city-search"),
    path("catalog/pincodes/lookup/", views.PincodeLookupAPIView.as_view(), name="catalog-pincode-lookup"),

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
    path("admin/catalog/cities/search/", views.AdminCitySearchAPIView.as_view(), name="admin-city-search"),
    path("admin/catalog/cities/bulk-insert/", views.AdminCityBulkInsertAPIView.as_view()),
    path("admin/catalog/cities/csv-upload/", views.AdminCityCsvUploadAPIView.as_view()),
    path("admin/catalog/cities/csv-sample/", views.AdminCityCsvSampleAPIView.as_view()),

    path("admin/catalog/states/", views.AdminStateListAPIView.as_view(), name="admin-states"),
    path("admin/catalog/states/create/", views.AdminStateCreateAPIView.as_view()),
    path("admin/catalog/states/detail/", views.AdminStateDetailAPIView.as_view()),
    path("admin/catalog/states/update/", views.AdminStateUpdateAPIView.as_view()),
    path("admin/catalog/states/delete/", views.AdminStateDeleteAPIView.as_view()),
    path("admin/catalog/states/bulk-insert/", views.AdminStateBulkInsertAPIView.as_view()),
    path("admin/catalog/states/csv-upload/", views.AdminStateCsvUploadAPIView.as_view()),
    path("admin/catalog/states/csv-sample/", views.AdminStateCsvSampleAPIView.as_view()),

    path("admin/catalog/pincodes/search/", views.AdminPincodeSearchAPIView.as_view()),
    path("admin/catalog/pincodes/create/", views.AdminPincodeCreateAPIView.as_view()),
    path("admin/catalog/pincodes/detail/", views.AdminPincodeDetailAPIView.as_view()),
    path("admin/catalog/pincodes/update/", views.AdminPincodeUpdateAPIView.as_view()),
    path("admin/catalog/pincodes/delete/", views.AdminPincodeDeleteAPIView.as_view()),
    path("admin/catalog/pincodes/bulk-insert/", views.AdminPincodeBulkInsertAPIView.as_view()),
    path("admin/catalog/pincodes/csv-upload/", views.AdminPincodeCsvUploadAPIView.as_view()),
    path("admin/catalog/pincodes/csv-sample/", views.AdminPincodeCsvSampleAPIView.as_view()),
]
