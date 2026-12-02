"""Plain serializers for payments."""
from rest_framework import serializers

from .models import PaymentOrder


class PaymentSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    plan_id = serializers.IntegerField(read_only=True)
    plan_name = serializers.CharField(read_only=True)
    duration_months = serializers.IntegerField(read_only=True)
    amount = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    currency = serializers.CharField(read_only=True)
    status = serializers.CharField(read_only=True)
    razorpay_order_id = serializers.CharField(read_only=True)
    razorpay_payment_id = serializers.CharField(read_only=True)
    invoice_number = serializers.CharField(read_only=True)
    subscription_id = serializers.IntegerField(read_only=True)
    failure_reason = serializers.CharField(read_only=True)
    paid_at = serializers.DateTimeField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)


class AdminPaymentSerializer(PaymentSerializer):
    supplier_id = serializers.IntegerField(read_only=True)
    business_name = serializers.CharField(source="supplier.business_name", read_only=True)
    supplier_email = serializers.EmailField(source="supplier.user.email", read_only=True)
    confirmed_by = serializers.CharField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)


class CreateOrderInputSerializer(serializers.Serializer):
    plan_id = serializers.IntegerField(min_value=1)


class VerifyInputSerializer(serializers.Serializer):
    """Exactly the 3 values Razorpay checkout gives the app after a successful payment."""

    razorpay_order_id = serializers.CharField(max_length=64)
    razorpay_payment_id = serializers.CharField(max_length=64)
    razorpay_signature = serializers.CharField(max_length=255)


class IdInputSerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1)


class PaymentSearchInputSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=PaymentOrder.Status.choices, required=False)
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=20)


class AdminPaymentSearchInputSerializer(PaymentSearchInputSerializer):
    supplier_id = serializers.IntegerField(min_value=1, required=False)
    plan_id = serializers.IntegerField(min_value=1, required=False)
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)
    search = serializers.CharField(max_length=100, required=False, allow_blank=True)
