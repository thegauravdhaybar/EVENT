"""
Catalog APIs: categories, event types, and the location master
(states, cities, pincodes) with bulk insert, CSV upload and CSV samples.

#A = admin   #S = supplier   #C = customer

Public lists show only active items. Admin APIs show everything and can
add / edit / delete. Ids are never in the URL; they go in the JSON body. An item that is already used by other records cannot be
deleted; set is_active=false instead.
"""
import math

from django.db.models import ProtectedError, Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from adminpanel.services import log_action
from common.permissions import IsAdmin

from . import locations
from .models import Category, City, EventType, Pincode, State
from .serializers import (
    AdminCategorySerializer,
    AdminCitySearchInputSerializer,
    AdminCitySerializer,
    AdminEventTypeSerializer,
    AdminPincodeSearchInputSerializer,
    AdminPincodeSerializer,
    AdminStateSerializer,
    BulkInsertInputSerializer,
    CategoryInputSerializer,
    CategorySerializer,
    CityInputSerializer,
    CitySearchInputSerializer,
    CitySerializer,
    CsvUploadInputSerializer,
    EventTypeInputSerializer,
    EventTypeSerializer,
    IdInputSerializer,
    PincodeInputSerializer,
    PincodeLookupInputSerializer,
    PincodeSerializer,
    StateInputSerializer,
    StateSerializer,
)


# ===========================================================================
# Public lists  (#S #C, also used by the admin panel)
# ===========================================================================

class CategoryListAPIView(APIView):
    """#S #C  GET /api/v1/catalog/categories/  -> active categories."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        categories = Category.objects.filter(is_active=True)
        return Response(CategorySerializer(categories, many=True).data)


class EventTypeListAPIView(APIView):
    """#S #C  GET /api/v1/catalog/event-types/  -> active event types."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        event_types = EventType.objects.filter(is_active=True)
        return Response(EventTypeSerializer(event_types, many=True).data)


class CityListAPIView(APIView):
    """#S #C  GET /api/v1/catalog/cities/  -> active cities."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        cities = City.objects.filter(is_active=True, state__is_active=True).select_related("state")
        return Response(CitySerializer(cities, many=True).data)


def page_response(queryset, serializer_class, filters):
    page, page_size = filters["page"], filters["page_size"]
    total = queryset.count()
    start = (page - 1) * page_size
    return Response({
        "count": total,
        "page": page,
        "page_size": page_size,
        "total_pages": math.ceil(total / page_size),
        "results": serializer_class(queryset[start:start + page_size], many=True).data,
    })


class StateListAPIView(APIView):
    """#S #C  GET /api/v1/catalog/states/  -> active states (first dropdown)."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        return Response(StateSerializer(State.objects.filter(is_active=True), many=True).data)


class CitySearchAPIView(APIView):
    """
    #S #C  POST /api/v1/catalog/cities/search/  {"state_id", "search", "page", "page_size" (max 500)}
    Second dropdown: active cities of the chosen state, A-Z.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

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

    def post(self, request):
        serializer = PincodeLookupInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        pincode = serializer.validated_data["pincode"]
        results = PincodeSerializer(locations.lookup_pincode(pincode), many=True).data
        return Response({"pincode": pincode, "found": bool(results), "results": results})


# ===========================================================================
# Admin management  (#A)
#
# Same 5 APIs for categories, event types and cities:
#   GET  .../            list (active and inactive)
#   POST .../create/     {"name": ..., ...}
#   POST .../detail/     {"id": 4}
#   POST .../update/     {"id": 4, ...only the fields to change}
#   POST .../delete/     {"id": 4}
#
# The base classes hold the shared code. Each catalog item only says which
# model and serializers to use.
# ===========================================================================

class CatalogAdminBase(APIView):
    permission_classes = [IsAdmin]

    model = None                 # e.g. Category
    output_serializer = None     # e.g. AdminCategorySerializer
    input_serializer = None      # e.g. CategoryInputSerializer
    log_name = ""                # e.g. "category" -> "category.create"

    def get_item(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return get_object_or_404(self.model, pk=serializer.validated_data["id"])

    def is_duplicate(self, values, exclude_id=None):
        """True when another item already has the same name (any letter case)."""
        duplicates = self.model.objects.filter(name__iexact=values["name"])
        if exclude_id:
            duplicates = duplicates.exclude(pk=exclude_id)
        return duplicates.exists()

    def check_duplicate(self, values, exclude_id=None):
        if self.is_duplicate(values, exclude_id):
            raise serializers.ValidationError({"name": ["An item with this name already exists."]})

    def current_values(self, item):
        """Values used for the duplicate check when only some fields change."""
        return {"name": item.name}


class CatalogAdminListAPIView(CatalogAdminBase):
    def get(self, request):
        return Response(self.output_serializer(self.model.objects.all(), many=True).data)


class CatalogAdminCreateAPIView(CatalogAdminBase):
    def post(self, request):
        serializer = self.input_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.check_duplicate(serializer.validated_data)

        item = self.model.objects.create(**serializer.validated_data)
        data = self.output_serializer(item).data
        log_action(request, action=f"{self.log_name}.create", target=item, after=dict(data))
        return Response(data, status=status.HTTP_201_CREATED)


class CatalogAdminDetailAPIView(CatalogAdminBase):
    def post(self, request):
        return Response(self.output_serializer(self.get_item(request)).data)


class CatalogAdminUpdateAPIView(CatalogAdminBase):
    def post(self, request):
        item = self.get_item(request)
        serializer = self.input_serializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        changes = serializer.validated_data

        self.check_duplicate({**self.current_values(item), **changes}, exclude_id=item.pk)

        before = dict(self.output_serializer(item).data)
        for field, value in changes.items():
            setattr(item, field, value)
        if changes:
            item.save(update_fields=[*changes, "updated_at"])

        after = dict(self.output_serializer(item).data)
        log_action(request, action=f"{self.log_name}.update", target=item, before=before, after=after)
        return Response(after)


class CatalogAdminDeleteAPIView(CatalogAdminBase):
    def post(self, request):
        item = self.get_item(request)
        item_id = item.pk
        before = dict(self.output_serializer(item).data)
        try:
            item.delete()
        except ProtectedError:
            return Response(
                {"message": "This item is in use. Set is_active to false instead.", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )
        item.pk = item_id  # keep the id for the audit log
        log_action(request, action=f"{self.log_name}.delete", target=item, before=before)
        return Response({"message": "Deleted."})


# ---- Categories -----------------------------------------------------------

class CategoryAdminMixin:
    model = Category
    output_serializer = AdminCategorySerializer
    input_serializer = CategoryInputSerializer
    log_name = "category"


class AdminCategoryListAPIView(CategoryAdminMixin, CatalogAdminListAPIView):
    """#A  GET  /api/v1/admin/catalog/categories/"""


class AdminCategoryCreateAPIView(CategoryAdminMixin, CatalogAdminCreateAPIView):
    """#A  POST /api/v1/admin/catalog/categories/create/"""


class AdminCategoryDetailAPIView(CategoryAdminMixin, CatalogAdminDetailAPIView):
    """#A  POST /api/v1/admin/catalog/categories/detail/   {"id"}"""


class AdminCategoryUpdateAPIView(CategoryAdminMixin, CatalogAdminUpdateAPIView):
    """#A  POST /api/v1/admin/catalog/categories/update/   {"id", ...}"""


class AdminCategoryDeleteAPIView(CategoryAdminMixin, CatalogAdminDeleteAPIView):
    """#A  POST /api/v1/admin/catalog/categories/delete/   {"id"}"""


# ---- Event types ----------------------------------------------------------

class EventTypeAdminMixin:
    model = EventType
    output_serializer = AdminEventTypeSerializer
    input_serializer = EventTypeInputSerializer
    log_name = "event_type"


class AdminEventTypeListAPIView(EventTypeAdminMixin, CatalogAdminListAPIView):
    """#A  GET  /api/v1/admin/catalog/event-types/"""


class AdminEventTypeCreateAPIView(EventTypeAdminMixin, CatalogAdminCreateAPIView):
    """#A  POST /api/v1/admin/catalog/event-types/create/"""


class AdminEventTypeDetailAPIView(EventTypeAdminMixin, CatalogAdminDetailAPIView):
    """#A  POST /api/v1/admin/catalog/event-types/detail/   {"id"}"""


class AdminEventTypeUpdateAPIView(EventTypeAdminMixin, CatalogAdminUpdateAPIView):
    """#A  POST /api/v1/admin/catalog/event-types/update/   {"id", ...}"""


class AdminEventTypeDeleteAPIView(EventTypeAdminMixin, CatalogAdminDeleteAPIView):
    """#A  POST /api/v1/admin/catalog/event-types/delete/   {"id"}"""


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
            result = locations.BULK[self.kind](rows, dry_run=dry_run)
        except locations.BulkErrors as problem:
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
        rows = locations.read_csv(data["file"])
        return self.run(request, rows, data["dry_run"], "csv")


class CsvSampleAPIView(APIView):
    permission_classes = [IsAdmin]
    kind = ""

    def get(self, request):
        from adminpanel.exports import csv_response

        header, rows = locations.SAMPLES[self.kind]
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
