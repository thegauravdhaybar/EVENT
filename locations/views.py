"""
Location master APIs: states, cities and pincodes, with bulk insert, CSV upload
and CSV samples. Moved here from the events app in batch 10; the URLs did not change.

#A = admin   #S = supplier   #C = customer

Public lists show only active items. Admin APIs show everything and can
add / edit / delete. Ids are never in the URL; they go in the JSON body. An item
that is already used by other records cannot be deleted; set is_active=false instead.
"""
from django.db.models import Q
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from adminpanel.services import log_action
from common.admin_crud import (
    CatalogAdminCreateAPIView,
    CatalogAdminDeleteAPIView,
    CatalogAdminDetailAPIView,
    CatalogAdminListAPIView,
    CatalogAdminUpdateAPIView,
    page_response,
)
from common.permissions import IsAdmin

from . import services
from .models import City, Pincode, State
from .serializers import (
    AdminCitySearchInputSerializer,
    AdminCitySerializer,
    AdminPincodeSearchInputSerializer,
    AdminPincodeSerializer,
    AdminStateSerializer,
    BulkInsertInputSerializer,
    CityInputSerializer,
    CitySearchInputSerializer,
    CitySerializer,
    CsvUploadInputSerializer,
    PincodeInputSerializer,
    PincodeLookupInputSerializer,
    PincodeSerializer,
    StateInputSerializer,
    StateSerializer,
)


# ===========================================================================
# Public dropdowns  (#S #C, also used by the admin panel)
# ===========================================================================

class CityListAPIView(APIView):
    """#S #C  GET /api/v1/catalog/cities/  -> active cities."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = []

    def get(self, request):
        cities = City.objects.filter(is_active=True, state__is_active=True).select_related("state")
        return Response(CitySerializer(cities, many=True).data)


class StateListAPIView(APIView):
    """#S #C  GET /api/v1/catalog/states/  -> active states (first dropdown)."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = []

    def get(self, request):
        return Response(StateSerializer(State.objects.filter(is_active=True), many=True).data)


class CitySearchAPIView(APIView):
    """
    #S #C  POST /api/v1/catalog/cities/search/  {"state_id", "search", "page", "page_size" (max 500)}
    Second dropdown: active cities of the chosen state, A-Z.
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = []

    def post(self, request):
        serializer = CitySearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data
        cities = City.objects.filter(is_active=True, state__is_active=True).select_related("state")
        if filters.get("state_id"):
            cities = cities.filter(state_id=filters["state_id"])
        if filters.get("search"):
            cities = cities.filter(name__icontains=filters["search"].strip())
        return page_response(cities, CitySerializer, filters)


class PincodeLookupAPIView(APIView):
    """
    #S #C  POST /api/v1/catalog/pincodes/lookup/  {"pincode": "411045"}
    -> {"pincode", "found", "results": [{"area_name", "city_id", "city", "state_id", "state", "state_code"}]}
    Fill city + state on forms when the user types a pincode. found=false is not an error.
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = []

    def post(self, request):
        serializer = PincodeLookupInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        pincode = serializer.validated_data["pincode"]
        results = PincodeSerializer(services.lookup_pincode(pincode), many=True).data
        return Response({"pincode": pincode, "found": bool(results), "results": results})


# ===========================================================================
# Admin management  (#A) - same 5 APIs per item (see common/admin_crud.py)
# ===========================================================================

# ---- States (unique name and code) ----------------------------------------

class StateAdminMixin:
    model = State
    output_serializer = AdminStateSerializer
    input_serializer = StateInputSerializer
    log_name = "state"

    def is_duplicate(self, values, exclude_id=None):
        duplicates = State.objects.filter(Q(name__iexact=values["name"]) | Q(code__iexact=values["code"]))
        if exclude_id:
            duplicates = duplicates.exclude(pk=exclude_id)
        return duplicates.exists()

    def check_duplicate(self, values, exclude_id=None):
        if self.is_duplicate(values, exclude_id):
            raise serializers.ValidationError({"name": ["A state with this name or code already exists."]})

    def current_values(self, item):
        return {"name": item.name, "code": item.code}


class AdminStateListAPIView(StateAdminMixin, CatalogAdminListAPIView):
    """#A  GET  /api/v1/admin/catalog/states/"""


class AdminStateCreateAPIView(StateAdminMixin, CatalogAdminCreateAPIView):
    """#A  POST /api/v1/admin/catalog/states/create/   {"name", "code", "gst_code", "is_active"}"""


class AdminStateDetailAPIView(StateAdminMixin, CatalogAdminDetailAPIView):
    """#A  POST /api/v1/admin/catalog/states/detail/   {"id"}"""


class AdminStateUpdateAPIView(StateAdminMixin, CatalogAdminUpdateAPIView):
    """#A  POST /api/v1/admin/catalog/states/update/   {"id", ...}"""


class AdminStateDeleteAPIView(StateAdminMixin, CatalogAdminDeleteAPIView):
    """#A  POST /api/v1/admin/catalog/states/delete/   {"id"}  (409 while it has cities)"""


# ---- Cities (unique by name + state) --------------------------------------

class CityAdminMixin:
    model = City
    output_serializer = AdminCitySerializer
    input_serializer = CityInputSerializer
    log_name = "city"

    def is_duplicate(self, values, exclude_id=None):
        duplicates = City.objects.filter(name__iexact=values["name"], state_id=values["state_id"])
        if exclude_id:
            duplicates = duplicates.exclude(pk=exclude_id)
        return duplicates.exists()

    def check_duplicate(self, values, exclude_id=None):
        if self.is_duplicate(values, exclude_id):
            raise serializers.ValidationError({"name": ["This city already exists in this state."]})

    def current_values(self, item):
        return {"name": item.name, "state_id": item.state_id}


class AdminCityListAPIView(CityAdminMixin, CatalogAdminListAPIView):
    """#A  GET  /api/v1/admin/catalog/cities/   (all; use search/ for big lists)"""

    def get(self, request):
        return Response(AdminCitySerializer(City.objects.select_related("state"), many=True).data)


class AdminCityCreateAPIView(CityAdminMixin, CatalogAdminCreateAPIView):
    """#A  POST /api/v1/admin/catalog/cities/create/   {"name", "state_id", "is_active"}"""


class AdminCityDetailAPIView(CityAdminMixin, CatalogAdminDetailAPIView):
    """#A  POST /api/v1/admin/catalog/cities/detail/   {"id"}"""


class AdminCityUpdateAPIView(CityAdminMixin, CatalogAdminUpdateAPIView):
    """#A  POST /api/v1/admin/catalog/cities/update/   {"id", ...}"""


class AdminCityDeleteAPIView(CityAdminMixin, CatalogAdminDeleteAPIView):
    """#A  POST /api/v1/admin/catalog/cities/delete/   {"id"}"""


class AdminCitySearchAPIView(APIView):
    """#A  POST /api/v1/admin/catalog/cities/search/  {"state_id", "search", "is_active", "page", "page_size"}"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = AdminCitySearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data
        cities = City.objects.select_related("state")
        if filters.get("state_id"):
            cities = cities.filter(state_id=filters["state_id"])
        if filters.get("search"):
            cities = cities.filter(name__icontains=filters["search"].strip())
        if filters["is_active"] is not None:
            cities = cities.filter(is_active=filters["is_active"])
        return page_response(cities, AdminCitySerializer, filters)


# ---- Pincodes (unique by pincode + city + area) ---------------------------

class PincodeAdminMixin:
    model = Pincode
    output_serializer = AdminPincodeSerializer
    input_serializer = PincodeInputSerializer
    log_name = "pincode"

    def is_duplicate(self, values, exclude_id=None):
        duplicates = Pincode.objects.filter(
            code=values["code"], city_id=values["city_id"], area_name__iexact=values.get("area_name", "")
        )
        if exclude_id:
            duplicates = duplicates.exclude(pk=exclude_id)
        return duplicates.exists()

    def check_duplicate(self, values, exclude_id=None):
        if self.is_duplicate(values, exclude_id):
            raise serializers.ValidationError({"code": ["This pincode and area already exist in this city."]})

    def current_values(self, item):
        return {"code": item.code, "city_id": item.city_id, "area_name": item.area_name}


class AdminPincodeCreateAPIView(PincodeAdminMixin, CatalogAdminCreateAPIView):
    """#A  POST /api/v1/admin/catalog/pincodes/create/   {"code", "city_id", "area_name", "is_active"}"""


class AdminPincodeDetailAPIView(PincodeAdminMixin, CatalogAdminDetailAPIView):
    """#A  POST /api/v1/admin/catalog/pincodes/detail/   {"id"}"""


class AdminPincodeUpdateAPIView(PincodeAdminMixin, CatalogAdminUpdateAPIView):
    """#A  POST /api/v1/admin/catalog/pincodes/update/   {"id", ...}"""


class AdminPincodeDeleteAPIView(PincodeAdminMixin, CatalogAdminDeleteAPIView):
    """#A  POST /api/v1/admin/catalog/pincodes/delete/   {"id"}"""


class AdminPincodeSearchAPIView(APIView):
    """
    #A  POST /api/v1/admin/catalog/pincodes/search/
        {"pincode" (full or first digits), "state_id", "city_id", "search" (area), "is_active", "page", "page_size"}
    """

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = AdminPincodeSearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data
        pincodes = Pincode.objects.select_related("city__state")
        if filters.get("pincode"):
            pincodes = pincodes.filter(code__startswith=filters["pincode"].strip())
        if filters.get("state_id"):
            pincodes = pincodes.filter(city__state_id=filters["state_id"])
        if filters.get("city_id"):
            pincodes = pincodes.filter(city_id=filters["city_id"])
        if filters.get("search"):
            pincodes = pincodes.filter(area_name__icontains=filters["search"].strip())
        if filters["is_active"] is not None:
            pincodes = pincodes.filter(is_active=filters["is_active"])
        return page_response(pincodes, AdminPincodeSerializer, filters)


# ===========================================================================
# Bulk insert, CSV upload, CSV sample  (#A)  - for states, cities and pincodes
#
#   POST .../bulk-insert/  JSON {"rows": [{...}], "dry_run": false}
#   POST .../csv-upload/   multipart: file (.csv) + dry_run
#   GET  .../csv-sample/   a CSV with the right columns and 2 example rows
#
# Rows are added or updated. All rows are checked first: if any has an error,
# nothing is saved and the answer (400) lists every error with its row number.
# Order for a new setup: states -> cities -> pincodes.
# ===========================================================================

class BulkBase(APIView):
    permission_classes = [IsAdmin]
    throttle_scope = "uploads"
    kind = ""  # "states" | "cities" | "pincodes"

    def run(self, request, rows, dry_run, source):
        try:
            result = services.BULK[self.kind](rows, dry_run=dry_run)
        except services.BulkErrors as problem:
            return Response(
                {
                    "message": f"{len(problem.errors)} row(s) have errors. Nothing was saved.",
                    "errors": {"rows": problem.errors},
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not dry_run:
            log_action(
                request, action=f"{self.kind}.bulk", target=None,
                after={"source": source, "created": result["created"], "updated": result["updated"]},
            )
        return Response(result, status=status.HTTP_200_OK if dry_run else status.HTTP_201_CREATED)


class BulkInsertAPIView(BulkBase):
    def post(self, request):
        serializer = BulkInsertInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        rows = [{str(key).strip().lower(): value for key, value in row.items()} for row in data["rows"]]
        return self.run(request, rows, data["dry_run"], "json")


class CsvUploadAPIView(BulkBase):
    def post(self, request):
        serializer = CsvUploadInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        rows = services.read_csv(data["file"])
        return self.run(request, rows, data["dry_run"], "csv")


class CsvSampleAPIView(APIView):
    permission_classes = [IsAdmin]
    kind = ""

    def get(self, request):
        from adminpanel.exports import csv_response

        header, rows = services.SAMPLES[self.kind]
        return csv_response(f"{self.kind}-sample", header, rows)


class AdminStateBulkInsertAPIView(BulkInsertAPIView):
    """#A  POST /api/v1/admin/catalog/states/bulk-insert/  {"rows": [{"name", "code", "gst_code", "is_active"}]}"""

    kind = "states"


class AdminStateCsvUploadAPIView(CsvUploadAPIView):
    """#A  POST /api/v1/admin/catalog/states/csv-upload/  file: name,code,gst_code,is_active"""

    kind = "states"


class AdminStateCsvSampleAPIView(CsvSampleAPIView):
    """#A  GET /api/v1/admin/catalog/states/csv-sample/"""

    kind = "states"


class AdminCityBulkInsertAPIView(BulkInsertAPIView):
    """#A  POST /api/v1/admin/catalog/cities/bulk-insert/  {"rows": [{"name", "state_code", "is_active"}]}"""

    kind = "cities"


class AdminCityCsvUploadAPIView(CsvUploadAPIView):
    """#A  POST /api/v1/admin/catalog/cities/csv-upload/  file: name,state_code,is_active"""

    kind = "cities"


class AdminCityCsvSampleAPIView(CsvSampleAPIView):
    """#A  GET /api/v1/admin/catalog/cities/csv-sample/"""

    kind = "cities"


class AdminPincodeBulkInsertAPIView(BulkInsertAPIView):
    """
    #A  POST /api/v1/admin/catalog/pincodes/bulk-insert/
        {"rows": [{"pincode", "area_name", "city", "state_code", "is_active"}]}
    """

    kind = "pincodes"


class AdminPincodeCsvUploadAPIView(CsvUploadAPIView):
    """#A  POST /api/v1/admin/catalog/pincodes/csv-upload/  file: pincode,area_name,city,state_code,is_active"""

    kind = "pincodes"


class AdminPincodeCsvSampleAPIView(CsvSampleAPIView):
    """#A  GET /api/v1/admin/catalog/pincodes/csv-sample/"""

    kind = "pincodes"
