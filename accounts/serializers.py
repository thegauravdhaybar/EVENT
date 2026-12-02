from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from rest_framework import serializers
from .models import SupplierProfile, User

from .models import User


class CustomerRegistrationSerializer(serializers.ModelSerializer):
    registration_role = User.Role.CUSTOMER

    password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
        max_length=128,
    )

    class Meta:
        model = User
        fields = ("id", "email", "phone", "password", "role")
        read_only_fields = ("id", "role")

    def validate_email(self, value):
        email = value.strip().lower()
        if User.objects.filter(email=email).exists():
            raise serializers.ValidationError(
                "An account with this email already exists."
            )
        return email

    def validate(self, attrs):
        user = User(email=attrs["email"], phone=attrs.get("phone", ""))

        try:
            validate_password(attrs["password"], user=user)
        except ValidationError as exc:
            raise serializers.ValidationError(
                {"password": exc.messages}
            ) from exc

        return attrs

    def create(self, validated_data):
        try:
            with transaction.atomic():
                return User.objects.create_user(
                    **validated_data,
                    role=self.registration_role,
                )
        except IntegrityError as exc:
            if User.objects.filter(email=validated_data["email"]).exists():
                raise serializers.ValidationError(
                    {"email": "An account with this email already exists."}
                ) from exc
            raise


class SupplierRegistrationSerializer(CustomerRegistrationSerializer):
    registration_role = User.Role.SUPPLIER
    
    
class SupplierProfileSerializer(serializers.ModelSerializer):
    about = serializers.CharField(
        max_length=2000,
        required=False,
        allow_blank=True,
    )

    class Meta:
        model = SupplierProfile
        fields = ("id", "business_name", "city", "about", "approval_status")
        read_only_fields = ("id", "approval_status")