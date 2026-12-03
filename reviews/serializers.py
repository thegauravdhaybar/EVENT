"""Plain serializers for reviews."""
from rest_framework import serializers


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

class ReviewSerializer(serializers.Serializer):
    """What everyone may see (public, supplier, customer)."""

    id = serializers.IntegerField(read_only=True)
    rating = serializers.IntegerField(read_only=True)
    comment = serializers.CharField(read_only=True)
    customer_name = serializers.SerializerMethodField()
    service = serializers.CharField(source="connection.request_item.category.name", read_only=True)
    event_type = serializers.CharField(source="request.event_type.name", read_only=True)
    listing_id = serializers.IntegerField(read_only=True, allow_null=True)
    listing_title = serializers.CharField(source="listing.title", read_only=True, default=None)
    supplier_reply = serializers.CharField(read_only=True)
    replied_at = serializers.DateTimeField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)

    def get_customer_name(self, review):
        """First name + last initial only, e.g. "Priya S."."""
        user = review.customer
        first = (user.first_name or "").strip()
        last = (user.last_name or "").strip()
        if first:
            return f"{first} {last[:1]}." if last else first
        return "Customer"


class MyReviewSerializer(ReviewSerializer):
    """The customer's own review (also shows the delivery answer)."""

    supplier_id = serializers.IntegerField(read_only=True)
    business_name = serializers.CharField(source="supplier.business_name", read_only=True)
    request_id = serializers.IntegerField(read_only=True)
    connection_id = serializers.IntegerField(read_only=True)
    delivered = serializers.BooleanField(read_only=True)


class SupplierReviewSerializer(ReviewSerializer):
    request_id = serializers.IntegerField(read_only=True)
    delivered = serializers.BooleanField(read_only=True)
    is_hidden = serializers.BooleanField(read_only=True)


class AdminReviewSerializer(SupplierReviewSerializer):
    supplier_id = serializers.IntegerField(read_only=True)
    business_name = serializers.CharField(source="supplier.business_name", read_only=True)
    customer_id = serializers.IntegerField(read_only=True)
    customer_email = serializers.EmailField(source="customer.email", read_only=True)
    connection_id = serializers.IntegerField(read_only=True)
    hidden_reason = serializers.CharField(read_only=True)
    ticket_ids = serializers.SerializerMethodField()

    def get_ticket_ids(self, review):
        return [ticket.pk for ticket in review.tickets.all()]


class ToReviewSerializer(serializers.Serializer):
    """A connected supplier the customer can still review."""

    connection_id = serializers.IntegerField(source="id", read_only=True)
    request_id = serializers.IntegerField(read_only=True)
    event_type = serializers.CharField(source="request.event_type.name", read_only=True)
    event_date = serializers.DateField(source="request.event_date", read_only=True)
    service = serializers.CharField(source="request_item.category.name", read_only=True)
    supplier_id = serializers.IntegerField(read_only=True)
    business_name = serializers.CharField(source="supplier.business_name", read_only=True)
    listing_id = serializers.IntegerField(source="lead.listing_id", read_only=True, default=None)
    listing_title = serializers.CharField(source="lead.listing.title", read_only=True, default=None)


# ---------------------------------------------------------------------------
# Input
# ---------------------------------------------------------------------------

class PageInputSerializer(serializers.Serializer):
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=20)


class ReviewCreateInputSerializer(serializers.Serializer):
    connection_id = serializers.IntegerField(min_value=1)
    rating = serializers.IntegerField(min_value=1, max_value=5)
    comment = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")
    delivered = serializers.BooleanField()

    def validate(self, data):
        if not data["delivered"] and not data["comment"].strip():
            raise serializers.ValidationError({"comment": ["Please tell us what went wrong."]})
        return data


class SupplierReviewSearchInputSerializer(PageInputSerializer):
    rating = serializers.IntegerField(required=False, min_value=1, max_value=5)


class ReplyInputSerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1)
    reply = serializers.CharField(max_length=2000)


class AdminReviewSearchInputSerializer(PageInputSerializer):
    supplier_id = serializers.IntegerField(required=False, min_value=1)
    customer_id = serializers.IntegerField(required=False, min_value=1)
    rating = serializers.IntegerField(required=False, min_value=1, max_value=5)
    max_rating = serializers.IntegerField(required=False, min_value=1, max_value=5)
    delivered = serializers.BooleanField(required=False, allow_null=True, default=None)
    is_hidden = serializers.BooleanField(required=False, allow_null=True, default=None)
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)


class HideInputSerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1)
    hidden = serializers.BooleanField()
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")

    def validate(self, data):
        if data["hidden"] and not data["reason"].strip():
            raise serializers.ValidationError({"reason": ["Give a reason for hiding the review."]})
        return data


class PublicReviewSearchInputSerializer(PageInputSerializer):
    listing_id = serializers.IntegerField(required=False, min_value=1)
    supplier_id = serializers.IntegerField(required=False, min_value=1)

    def validate(self, data):
        if not data.get("listing_id") and not data.get("supplier_id"):
            raise serializers.ValidationError("Send listing_id or supplier_id.")
        return data
