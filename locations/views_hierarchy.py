import math

from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from common.permissions import IsAdmin

from .models import City, District, State, Taluka


def _city_dict(city):
    return {
        "id": city.pk,
        "name": city.name,
        "pincode": city.pincode,
        "office_name": city.office_name,
        "office_type": city.office_type,
        "office_type_label": city.office_type_label,
        "is_delivery": city.is_delivery,
        "head_office": city.head_office,
        "division": city.division,
        "region": city.region,
        "circle": city.circle,
        "latitude": str(city.latitude) if city.latitude is not None else None,
        "longitude": str(city.longitude) if city.longitude is not None else None,
        "is_active": city.is_active,
        "state": {"id": city.state_id, "name": city.state.name, "code": city.state.code} if city.state_id else None,
        "district": {"id": city.district_id, "name": city.district.name} if city.district_id else None,
        "taluka": {"id": city.taluka_id, "name": city.taluka.name} if city.taluka_id else None,
    }


def _district_dict(district):
    return {
        "id": district.pk,
        "name": district.name,
        "state_id": district.state_id,
        "state_name": district.state.name,
        "is_active": district.is_active,
    }


def _taluka_dict(taluka):
    return {
        "id": taluka.pk,
        "name": taluka.name,
        "district_id": taluka.district_id,
        "district_name": taluka.district.name,
        "state_id": taluka.district.state_id,
        "is_active": taluka.is_active,
    }


class PublicDistrictListAPIView(APIView):
    """Public: POST /api/v1/catalog/districts/ {"state_id": ...}"""

    permission_classes = [AllowAny]

    def post(self, request):
        qs = District.objects.filter(is_active=True, state__is_active=True).select_related("state").order_by("name")
        state_id = request.data.get("state_id")
        if state_id:
            qs = qs.filter(state_id=state_id)
        return Response([_district_dict(d) for d in qs])


class PublicTalukaListAPIView(APIView):
    """Public: POST /api/v1/catalog/talukas/ {"district_id": ...}"""

    permission_classes = [AllowAny]

    def post(self, request):
        qs = (
            Taluka.objects.filter(is_active=True, district__is_active=True)
            .select_related("district__state")
            .order_by("name")
        )
        district_id = request.data.get("district_id")
        if district_id:
            qs = qs.filter(district_id=district_id)
        return Response([_taluka_dict(t) for t in qs])


class PublicCityByParentAPIView(APIView):
    """Public: POST /api/v1/catalog/cities/by-parent/ {"state_id"?, "district_id"?, "taluka_id"?}"""

    permission_classes = [AllowAny]

    def post(self, request):
        qs = (
            City.objects.filter(is_active=True, state__is_active=True)
            .select_related("state", "district", "taluka")
            .order_by("name")
        )
        if request.data.get("state_id"):
            qs = qs.filter(state_id=request.data["state_id"])
        if request.data.get("district_id"):
            qs = qs.filter(district_id=request.data["district_id"])
        if request.data.get("taluka_id"):
            qs = qs.filter(taluka_id=request.data["taluka_id"])
        return Response([_city_dict(c) for c in qs[:500]])


class LocationSearchInputSerializer(serializers.Serializer):
    pincode = serializers.CharField(max_length=6, required=False, allow_blank=True, default="")
    city = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    page = serializers.IntegerField(min_value=1, required=False, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=100, required=False, default=20)


class LocationSearchAPIView(APIView):
    """Public: POST /api/v1/catalog/locations/search/ {"pincode"?, "city"?, "page", "page_size"}"""

    permission_classes = [AllowAny]

    def post(self, request):
        s = LocationSearchInputSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        data = s.validated_data

        qs = (
            City.objects.filter(is_active=True, state__is_active=True)
            .select_related("state", "district", "taluka")
            .order_by("name", "pincode", "id")
        )
        if data["pincode"].strip():
            qs = qs.filter(pincode__startswith=data["pincode"].strip())
        if data["city"].strip():
            qs = qs.filter(name__icontains=data["city"].strip())

        page, page_size = data["page"], data["page_size"]
        total = qs.count()
        start = (page - 1) * page_size
        return Response({
            "count": total,
            "page": page,
            "page_size": page_size,
            "total_pages": math.ceil(total / page_size) if total else 0,
            "results": [_city_dict(c) for c in qs[start:start + page_size]],
        })


# ---- Admin: District ----

class AdminDistrictListAPIView(APIView):
    permission_classes = [IsAdmin]

    def post(self, request):
        qs = District.objects.select_related("state").order_by("name")
        state_id = request.data.get("state_id")
        if state_id:
            qs = qs.filter(state_id=state_id)
        return Response([_district_dict(d) for d in qs[:200]])


class AdminDistrictCreateAPIView(APIView):
    permission_classes = [IsAdmin]

    def post(self, request):
        name = (request.data.get("name") or "").strip()
        state_id = request.data.get("state_id")
        if not name or not state_id:
            return Response({"message": "name and state_id are required."}, status=status.HTTP_400_BAD_REQUEST)
        state = get_object_or_404(State, pk=state_id)
        district = District.objects.create(name=name, state=state)
        return Response(_district_dict(district), status=status.HTTP_201_CREATED)


class AdminDistrictDetailAPIView(APIView):
    permission_classes = [IsAdmin]

    def post(self, request):
        district = get_object_or_404(District.objects.select_related("state"), pk=request.data.get("id"))
        return Response(_district_dict(district))


class AdminDistrictUpdateAPIView(APIView):
    permission_classes = [IsAdmin]

    def post(self, request):
        district = get_object_or_404(District.objects.select_related("state"), pk=request.data.get("id"))
        if "name" in request.data and (request.data["name"] or "").strip():
            district.name = request.data["name"].strip()
        if "state_id" in request.data:
            district.state = get_object_or_404(State, pk=request.data["state_id"])
        district.save()
        return Response(_district_dict(district))


class AdminDistrictToggleAPIView(APIView):
    permission_classes = [IsAdmin]
    active_value = True

    def post(self, request):
        district = get_object_or_404(District.objects.select_related("state"), pk=request.data.get("id"))
        district.is_active = self.active_value
        district.save(update_fields=["is_active", "updated_at"])
        return Response(_district_dict(district))


# ---- Admin: Taluka ----

class AdminTalukaListAPIView(APIView):
    permission_classes = [IsAdmin]

    def post(self, request):
        qs = Taluka.objects.select_related("district__state").order_by("name")
        district_id = request.data.get("district_id")
        if district_id:
            qs = qs.filter(district_id=district_id)
        return Response([_taluka_dict(t) for t in qs[:200]])


class AdminTalukaCreateAPIView(APIView):
    permission_classes = [IsAdmin]

    def post(self, request):
        name = (request.data.get("name") or "").strip()
        district_id = request.data.get("district_id")
        if not name or not district_id:
            return Response({"message": "name and district_id are required."}, status=status.HTTP_400_BAD_REQUEST)
        district = get_object_or_404(District, pk=district_id)
        taluka = Taluka.objects.create(name=name, district=district)
        return Response(_taluka_dict(taluka), status=status.HTTP_201_CREATED)


class AdminTalukaDetailAPIView(APIView):
    permission_classes = [IsAdmin]

    def post(self, request):
        taluka = get_object_or_404(Taluka.objects.select_related("district__state"), pk=request.data.get("id"))
        return Response(_taluka_dict(taluka))


class AdminTalukaUpdateAPIView(APIView):
    permission_classes = [IsAdmin]

    def post(self, request):
        taluka = get_object_or_404(Taluka.objects.select_related("district__state"), pk=request.data.get("id"))
        if "name" in request.data and (request.data["name"] or "").strip():
            taluka.name = request.data["name"].strip()
        if "district_id" in request.data:
            taluka.district = get_object_or_404(District, pk=request.data["district_id"])
        taluka.save()
        return Response(_taluka_dict(taluka))


class AdminTalukaToggleAPIView(APIView):
    permission_classes = [IsAdmin]
    active_value = True

    def post(self, request):
        taluka = get_object_or_404(Taluka.objects.select_related("district__state"), pk=request.data.get("id"))
        taluka.is_active = self.active_value
        taluka.save(update_fields=["is_active", "updated_at"])
        return Response(_taluka_dict(taluka))


# ---- Admin: State & City deactivate / reactivate ----

class AdminStateToggleAPIView(APIView):
    permission_classes = [IsAdmin]
    active_value = True

    def post(self, request):
        state = get_object_or_404(State, pk=request.data.get("id"))
        state.is_active = self.active_value
        state.save(update_fields=["is_active", "updated_at"])
        return Response({"id": state.pk, "name": state.name, "is_active": state.is_active})


class AdminCityToggleAPIView(APIView):
    permission_classes = [IsAdmin]
    active_value = True

    def post(self, request):
        city = get_object_or_404(City.objects.select_related("state", "district", "taluka"), pk=request.data.get("id"))
        city.is_active = self.active_value
        city.save(update_fields=["is_active", "updated_at"])
        return Response(_city_dict(city))
