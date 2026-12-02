"""Plain serializers for subscriptions."""
from rest_framework import serializers

from .models import SubscriptionPlan, SupplierSubscription


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

class PlanSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)
    duration_months = serializers.IntegerField(read_only=True)
    price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    max_active_listings = serializers.IntegerField(read_only=True)
    is_featured = serializers.BooleanField(read_only=True)


class AdminPlanSerializer(PlanSerializer):
    is_active = serializers.BooleanField(read_only=True)
    sort_order = serializers.IntegerField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)


class SubscriptionSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    plan_id = serializers.IntegerField(read_only=True)
    plan_name = serializers.CharField(source="plan.name", read_only=True)
    status = serializers.CharField(read_only=True)
    source = serializers.CharField(read_only=True)
    starts_at = serializers.DateTimeField(read_only=True)
    expires_at = serializers.DateTimeField(read_only=True)
    price_paid = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    max_active_listings = serializers.IntegerField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)


class AdminSubscriptionSerializer(SubscriptionSerializer):
    supplier_id = serializers.IntegerField(read_only=True)
    business_name = serializers.CharField(source="supplier.business_name", read_only=True)
    supplier_email = serializers.EmailField(source="supplier.user.email", read_only=True)
    note = serializers.CharField(read_only=True)
    created_by_email = serializers.EmailField(source="created_by.email", read_only=True, default=None)


# ---------------------------------------------------------------------------
# Input
# ---------------------------------------------------------------------------

class IdInputSerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1)


class PlanInputSerializer(serializers.Serializer):
    """Admin create (all required fields) and update (partial=True)."""

    name = serializers.CharField(max_length=100)
    description = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    duration_months = serializers.ChoiceField(choices=SubscriptionPlan.Duration.choices)
    price = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=0)
    max_active_listings = serializers.IntegerField(min_value=1, max_value=1000)
    is_featured = serializers.BooleanField(required=False)
    is_active = serializers.BooleanField(required=False)
    sort_order = serializers.IntegerField(min_value=0, required=False)

    def validate_name(self, value):
        return value.strip()


class AdminSubscriptionSearchInputSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=SupplierSubscription.Status.choices, required=False)
    supplier_id = serializers.IntegerField(min_value=1, required=False)
    plan_id = serializers.IntegerField(min_value=1, required=False)
    expiring_within_days = serializers.IntegerField(min_value=0, max_value=365, required=False)
    search = serializers.CharField(max_length=100, required=False, allow_blank=True)
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=20)


class ManualActivateInputSerializer(serializers.Serializer):
    """Admin turns on a plan for an offline payment."""

    supplier_id = serializers.IntegerField(min_value=1)
    plan_id = serializers.IntegerField(min_value=1)
    note = serializers.CharField(max_length=1000)


class ExtendInputSerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1)
    days = serializers.IntegerField(min_value=1, max_value=365)
    reason = serializers.CharField(max_length=1000)


class CancelInputSerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1)
    reason = serializers.CharField(max_length=1000)
