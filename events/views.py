"""
Catalog APIs: categories and event types.
The location master (states, cities, pincodes) is in the locations app.

#A = admin   #S = supplier   #C = customer

Public lists show only active items. Admin APIs show everything and can
add / edit / delete. Ids are never in the URL; they go in the JSON body. An item that is already used by other records cannot be
deleted; set is_active=false instead.
"""
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from common.admin_crud import (
    CatalogAdminCreateAPIView,
    CatalogAdminDeleteAPIView,
    CatalogAdminDetailAPIView,
    CatalogAdminListAPIView,
    CatalogAdminUpdateAPIView,
)

from .models import Category, EventType
from .serializers import (
    AdminCategorySerializer,
    AdminEventTypeSerializer,
    CategoryInputSerializer,
    CategorySerializer,
    EventTypeInputSerializer,
    EventTypeSerializer,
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


# ===========================================================================
# Admin management  (#A)
# Same 5 APIs for categories and event types (see common/admin_crud.py).
# ===========================================================================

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
