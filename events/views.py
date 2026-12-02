"""
Catalog APIs: categories, event types, cities.

#A = admin   #S = supplier   #C = customer

Public lists show only active items. Admin APIs show everything and can
add / edit / delete. Ids are never in the URL; they go in the JSON body. An item that is already used by other records cannot be
deleted; set is_active=false instead.
"""
from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from adminpanel.services import log_action
from common.permissions import IsAdmin

from .models import Category, City, EventType
from .serializers import (
    AdminCategorySerializer,
    AdminCitySerializer,
    AdminEventTypeSerializer,
    CategoryInputSerializer,
    CategorySerializer,
    CityInputSerializer,
    CitySerializer,
    EventTypeInputSerializer,
    EventTypeSerializer,
    IdInputSerializer,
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
        cities = City.objects.filter(is_active=True)
        return Response(CitySerializer(cities, many=True).data)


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


# ---- Cities (unique by name + state) --------------------------------------

class CityAdminMixin:
    model = City
    output_serializer = AdminCitySerializer
    input_serializer = CityInputSerializer
    log_name = "city"

    def is_duplicate(self, values, exclude_id=None):
        duplicates = City.objects.filter(name__iexact=values["name"], state__iexact=values["state"])
        if exclude_id:
            duplicates = duplicates.exclude(pk=exclude_id)
        return duplicates.exists()

    def check_duplicate(self, values, exclude_id=None):
        if self.is_duplicate(values, exclude_id):
            raise serializers.ValidationError({"name": ["This city already exists in this state."]})

    def current_values(self, item):
        return {"name": item.name, "state": item.state}


class AdminCityListAPIView(CityAdminMixin, CatalogAdminListAPIView):
    """#A  GET  /api/v1/admin/catalog/cities/"""


class AdminCityCreateAPIView(CityAdminMixin, CatalogAdminCreateAPIView):
    """#A  POST /api/v1/admin/catalog/cities/create/"""


class AdminCityDetailAPIView(CityAdminMixin, CatalogAdminDetailAPIView):
    """#A  POST /api/v1/admin/catalog/cities/detail/   {"id"}"""


class AdminCityUpdateAPIView(CityAdminMixin, CatalogAdminUpdateAPIView):
    """#A  POST /api/v1/admin/catalog/cities/update/   {"id", ...}"""


class AdminCityDeleteAPIView(CityAdminMixin, CatalogAdminDeleteAPIView):
    """#A  POST /api/v1/admin/catalog/cities/delete/   {"id"}"""
