from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.generics import CreateAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .models import SupplierProfile, User
from .serializers import (
    CustomerRegistrationSerializer,
    SupplierProfileSerializer,
    SupplierRegistrationSerializer,
)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def current_user(request):
    user = request.user
    return Response({
        "id": user.id,
        "email": user.email,
        "role": user.role,
    })


class CustomerRegistrationView(CreateAPIView):
    serializer_class = CustomerRegistrationSerializer
    authentication_classes = []
    permission_classes = [AllowAny]


class SupplierRegistrationView(CustomerRegistrationView):
    serializer_class = SupplierRegistrationSerializer


@api_view(["GET", "POST", "PATCH"])
@permission_classes([IsAuthenticated])
def create_supplier_profile(request):
    if request.user.role != User.Role.SUPPLIER:
        return Response(
            {"detail": "Only suppliers can access this endpoint."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if request.method in ("GET", "PATCH"):
        try:
            profile = SupplierProfile.objects.get(user=request.user)
        except SupplierProfile.DoesNotExist:
            return Response(
                {"detail": "Supplier profile does not exist."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if request.method == "PATCH":
            serializer = SupplierProfileSerializer(
                profile,
                data=request.data,
                partial=True,
            )
            serializer.is_valid(raise_exception=True)

            changes = serializer.validated_data
            if changes:
                for field, value in changes.items():
                    setattr(profile, field, value)
                profile.save(update_fields=list(changes))

        return Response(SupplierProfileSerializer(profile).data)

    serializer = SupplierProfileSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    profile, created = SupplierProfile.objects.get_or_create(
        user=request.user,
        defaults=serializer.validated_data,
    )

    if not created:
        return Response(
            {"detail": "Your supplier profile already exists."},
            status=status.HTTP_409_CONFLICT,
        )

    return Response(
        SupplierProfileSerializer(profile).data,
        status=status.HTTP_201_CREATED,
    )