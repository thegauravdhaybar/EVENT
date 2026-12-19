"""
Location master URLs (states, cities, pincodes). Mounted under /api/v1/ in config/urls.py.
The paths are the same as before batch 10 (they stay under catalog/).

#A = admin   #S = supplier   #C = customer
"""
from django.urls import path

from . import views
from . import views_hierarchy as vh

urlpatterns = [
    # ---- Public (#S #C) ----------------------------------------------------
    path("catalog/cities/", views.CityListAPIView.as_view(), name="catalog-cities"),
    path("catalog/states/", views.StateListAPIView.as_view(), name="catalog-states"),
    path("catalog/districts/", vh.PublicDistrictListAPIView.as_view(), name="catalog-districts"),
    path("catalog/talukas/", vh.PublicTalukaListAPIView.as_view(), name="catalog-talukas"),
    path("catalog/cities/by-parent/", vh.PublicCityByParentAPIView.as_view(), name="catalog-cities-by-parent"),
    path("catalog/cities/search/", views.CitySearchAPIView.as_view(), name="catalog-city-search"),
    path("catalog/pincodes/lookup/", views.PincodeLookupAPIView.as_view(), name="catalog-pincode-lookup"),
    path("catalog/locations/search/", vh.LocationSearchAPIView.as_view(), name="catalog-location-search"),

    # ---- #A admin (id goes in the JSON body) -------------------------------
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

    # ---- #A admin: districts, talukas, deactivate/reactivate ---------------
    path("admin/catalog/districts/", vh.AdminDistrictListAPIView.as_view()),
    path("admin/catalog/districts/create/", vh.AdminDistrictCreateAPIView.as_view()),
    path("admin/catalog/districts/detail/", vh.AdminDistrictDetailAPIView.as_view()),
    path("admin/catalog/districts/update/", vh.AdminDistrictUpdateAPIView.as_view()),
    path("admin/catalog/districts/deactivate/", vh.AdminDistrictToggleAPIView.as_view(active_value=False)),
    path("admin/catalog/districts/reactivate/", vh.AdminDistrictToggleAPIView.as_view(active_value=True)),

    path("admin/catalog/talukas/", vh.AdminTalukaListAPIView.as_view()),
    path("admin/catalog/talukas/create/", vh.AdminTalukaCreateAPIView.as_view()),
    path("admin/catalog/talukas/detail/", vh.AdminTalukaDetailAPIView.as_view()),
    path("admin/catalog/talukas/update/", vh.AdminTalukaUpdateAPIView.as_view()),
    path("admin/catalog/talukas/deactivate/", vh.AdminTalukaToggleAPIView.as_view(active_value=False)),
    path("admin/catalog/talukas/reactivate/", vh.AdminTalukaToggleAPIView.as_view(active_value=True)),

    path("admin/catalog/states/deactivate/", vh.AdminStateToggleAPIView.as_view(active_value=False)),
    path("admin/catalog/states/reactivate/", vh.AdminStateToggleAPIView.as_view(active_value=True)),
    path("admin/catalog/cities/deactivate/", vh.AdminCityToggleAPIView.as_view(active_value=False)),
    path("admin/catalog/cities/reactivate/", vh.AdminCityToggleAPIView.as_view(active_value=True)),
]
