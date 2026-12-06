"""
Shared admin CRUD views for master data (catalog and locations).

Same 5 APIs for every item:
  GET  .../            list (active and inactive)
  POST .../create/     {"name": ..., ...}
  POST .../detail/     {"id": 4}
  POST .../update/     {"id": 4, ...only the fields to change}
  POST .../delete/     {"id": 4}

The base classes hold the shared code. Each item only says which model and
serializers to use.
"""
import math

from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from adminpanel.services import log_action
from common.permissions import IsAdmin


class IdInputSerializer(serializers.Serializer):
    """{"id": 4} - used by detail and delete APIs."""

    id = serializers.IntegerField(min_value=1)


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
