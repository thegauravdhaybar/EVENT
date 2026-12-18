"""Plain serializers for event requests, leads and connections."""
from django.utils import timezone
from rest_framework import serializers

from common.storage.s3 import file_url
from events.models import Category, EventType, VenueType
from locations.models import City
from locations.services import LocationFilterInputSerializer, check_pincode

from .models import EventRequest, Lead


# ===========================================================================
# Output: small pieces
# ===========================================================================

class NamedItemSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)


class CitySerializer(NamedItemSerializer):
    state = serializers.CharField(source="state.name", read_only=True)
    state_id = serializers.IntegerField(read_only=True)
    state_code = serializers.CharField(source="state.code", read_only=True)


class ListingShortSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    title = serializers.CharField(read_only=True)
    price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    price_unit = serializers.CharField(read_only=True)


class SupplierPreferenceSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    listing = ListingShortSerializer(read_only=True)
    supplier_id = serializers.IntegerField(source="listing.supplier_id", read_only=True)
    business_name = serializers.CharField(source="listing.supplier.business_name", read_only=True)
    priority = serializers.IntegerField(read_only=True)
    status = serializers.CharField(read_only=True)


class CustomerLeadSerializer(serializers.Serializer):
    """Lead summary shown to the customer (no private supplier contact details before Connection)."""

    id = serializers.IntegerField(read_only=True)
    supplier_id = serializers.IntegerField(read_only=True)
    business_name = serializers.CharField(source="supplier.business_name", read_only=True)
    listing = ListingShortSerializer(read_only=True, allow_null=True)
    status = serializers.CharField(read_only=True)
    supplier_message = serializers.CharField(read_only=True)
    quoted_price = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True, allow_null=True)
    decline_reason = serializers.CharField(read_only=True)
    expires_at = serializers.DateTimeField(read_only=True)
    responded_at = serializers.DateTimeField(read_only=True)
    customer_decision_status = serializers.CharField(read_only=True)
    customer_decision_deadline = serializers.DateTimeField(read_only=True)
    customer_decided_at = serializers.DateTimeField(read_only=True)
    customer_rejection_reason = serializers.CharField(read_only=True)


class ItemSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    category = NamedItemSerializer(read_only=True)
    preferred_listing = ListingShortSerializer(read_only=True, allow_null=True)
    selection_status = serializers.CharField(read_only=True)
    current_preference_priority = serializers.IntegerField(read_only=True, allow_null=True)
    confirmed_lead_id = serializers.IntegerField(read_only=True, allow_null=True)
    supplier_preferences = SupplierPreferenceSerializer(many=True, read_only=True)
    leads = CustomerLeadSerializer(many=True, read_only=True)
    quantity = serializers.IntegerField(read_only=True)
    notes = serializers.CharField(read_only=True)


class HistorySerializer(serializers.Serializer):
    from_status = serializers.CharField(read_only=True)
    to_status = serializers.CharField(read_only=True)
    note = serializers.CharField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)


class SupplierContactSerializer(serializers.Serializer):
    """Shown to the customer ONLY after admin connects them."""

    id = serializers.IntegerField(read_only=True)
    business_name = serializers.CharField(read_only=True)
    owner_name = serializers.CharField(read_only=True)
    city = serializers.CharField(source="city.name", read_only=True, default="")
    state = serializers.CharField(source="city.state.name", read_only=True, default="")
    email = serializers.EmailField(source="user.email", read_only=True)
    phone = serializers.CharField(source="user.phone", read_only=True)
    photo_url = serializers.SerializerMethodField()

    def get_photo_url(self, supplier):
        return file_url(supplier.user.photo, self.context.get("request"))


class CustomerContactSerializer(serializers.Serializer):
    """Shown to the supplier ONLY after admin connects them."""

    full_name = serializers.SerializerMethodField()
    email = serializers.EmailField(source="customer.email", read_only=True)
    phone = serializers.CharField(source="customer.phone", read_only=True)

    def get_full_name(self, event_request):
        profile = getattr(event_request.customer, "customer_profile", None)
        name = profile.full_name if profile else ""
        return name or event_request.customer.get_full_name()


class CustomerConnectionSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    request_item_id = serializers.IntegerField(read_only=True)
    category = serializers.CharField(source="request_item.category.name", read_only=True)
    supplier = SupplierContactSerializer(read_only=True)
    agreed_price = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True, allow_null=True)
    connected_at = serializers.DateTimeField(read_only=True)
    job_done_at = serializers.DateTimeField(read_only=True)


# ===========================================================================
# Output: customer
# ===========================================================================

class RequestCardSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    event_type = NamedItemSerializer(read_only=True)
    event_date = serializers.DateField(read_only=True)
    city = CitySerializer(read_only=True)
    guest_count = serializers.IntegerField(read_only=True)
    status = serializers.CharField(read_only=True)
    item_count = serializers.SerializerMethodField()
    created_at = serializers.DateTimeField(read_only=True)

    def get_item_count(self, event_request):
        return len(event_request.items.all())


class RequestDetailSerializer(RequestCardSerializer):
    venue_type = NamedItemSerializer(read_only=True, allow_null=True)  # null when not chosen
    venue = serializers.CharField(read_only=True)
    venue_address = serializers.CharField(read_only=True)
    landmark = serializers.CharField(read_only=True)
    venue_pincode = serializers.CharField(read_only=True)
    budget = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True, allow_null=True)
    notes = serializers.CharField(read_only=True)
    cancel_reason = serializers.CharField(read_only=True)
    items = ItemSerializer(many=True, read_only=True)
    estimated_total = serializers.SerializerMethodField()
    connections = CustomerConnectionSerializer(many=True, read_only=True)
    submitted_at = serializers.DateTimeField(read_only=True)
    confirmed_at = serializers.DateTimeField(read_only=True)
    completed_at = serializers.DateTimeField(read_only=True)
    cancelled_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)

    def get_estimated_total(self, event_request):
        from .services import estimated_total

        return str(estimated_total(event_request))


# ===========================================================================
# Output: admin
# ===========================================================================

class AdminRequestCardSerializer(RequestCardSerializer):
    customer_id = serializers.IntegerField(read_only=True)
    customer_email = serializers.EmailField(source="customer.email", read_only=True)
    assigned_to_email = serializers.EmailField(source="assigned_to.email", read_only=True, default=None)
    submitted_at = serializers.DateTimeField(read_only=True)


class AdminLeadSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    supplier_id = serializers.IntegerField(read_only=True)
    business_name = serializers.CharField(source="supplier.business_name", read_only=True)
    listing = ListingShortSerializer(read_only=True, allow_null=True)
    status = serializers.CharField(read_only=True)
    admin_message = serializers.CharField(read_only=True)
    supplier_message = serializers.CharField(read_only=True)
    quoted_price = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True, allow_null=True)
    decline_reason = serializers.CharField(read_only=True)
    expires_at = serializers.DateTimeField(read_only=True)
    viewed_at = serializers.DateTimeField(read_only=True)
    responded_at = serializers.DateTimeField(read_only=True)
    customer_decision_status = serializers.CharField(read_only=True)
    customer_decision_deadline = serializers.DateTimeField(read_only=True)
    customer_decided_at = serializers.DateTimeField(read_only=True)
    customer_rejection_reason = serializers.CharField(read_only=True)
    is_connected = serializers.SerializerMethodField()

    def get_is_connected(self, lead):
        return hasattr(lead, "connection") and lead.connection is not None


class AdminItemSerializer(ItemSerializer):
    leads = AdminLeadSerializer(many=True, read_only=True)


class AdminNoteSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    author_email = serializers.EmailField(source="author.email", read_only=True, default=None)
    text = serializers.CharField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)


class AdminConnectionSerializer(CustomerConnectionSerializer):
    lead_id = serializers.IntegerField(read_only=True)
    platform_fee = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True, allow_null=True)
    connected_by_email = serializers.EmailField(source="connected_by.email", read_only=True, default=None)


class AdminRequestDetailSerializer(RequestDetailSerializer):
    customer_id = serializers.IntegerField(read_only=True)
    customer = serializers.SerializerMethodField()
    assigned_to_id = serializers.IntegerField(read_only=True)
    assigned_to_email = serializers.EmailField(source="assigned_to.email", read_only=True, default=None)
    first_response_at = serializers.DateTimeField(read_only=True)
    items = AdminItemSerializer(many=True, read_only=True)
    connections = AdminConnectionSerializer(many=True, read_only=True)
    admin_notes = AdminNoteSerializer(many=True, read_only=True)
    history = HistorySerializer(many=True, read_only=True)

    def get_customer(self, event_request):
        return CustomerContactSerializer(event_request).data


class SuggestionSerializer(serializers.Serializer):
    """A listing that fits a request item (admin matching screen)."""

    listing_id = serializers.IntegerField(source="id", read_only=True)
    title = serializers.CharField(read_only=True)
    price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    price_unit = serializers.CharField(read_only=True)
    supplier_id = serializers.IntegerField(read_only=True)
    business_name = serializers.CharField(source="supplier.business_name", read_only=True)
    already_sent = serializers.SerializerMethodField()
    within_budget = serializers.SerializerMethodField()

    def get_already_sent(self, listing):
        return listing.supplier_id in self.context.get("sent_supplier_ids", set())

    def get_within_budget(self, listing):
        budget = self.context.get("budget")
        return None if budget is None else listing.price <= budget


# ===========================================================================
# Output: supplier
# ===========================================================================

class SupplierLeadCardSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    status = serializers.CharField(read_only=True)
    category = serializers.CharField(source="request_item.category.name", read_only=True)
    event_type = serializers.CharField(source="request_item.request.event_type.name", read_only=True)
    event_date = serializers.DateField(source="request_item.request.event_date", read_only=True)
    city = serializers.CharField(source="request_item.request.city.name", read_only=True)
    city_id = serializers.IntegerField(source="request_item.request.city_id", read_only=True)
    state = serializers.CharField(source="request_item.request.city.state.name", read_only=True)
    listing_title = serializers.CharField(source="listing.title", read_only=True, default=None)
    expires_at = serializers.DateTimeField(read_only=True)
    is_expired = serializers.SerializerMethodField()
    created_at = serializers.DateTimeField(read_only=True)

    def get_is_expired(self, lead):
        return lead.status == Lead.Status.EXPIRED or (
            lead.status in (Lead.Status.SENT, Lead.Status.VIEWED) and lead.expires_at <= timezone.now()
        )


class SupplierLeadDetailSerializer(SupplierLeadCardSerializer):
    request_id = serializers.IntegerField(source="request_item.request_id", read_only=True)
    venue_type = serializers.CharField(source="request_item.request.venue_type.name", read_only=True, default=None)
    venue = serializers.CharField(source="request_item.request.venue", read_only=True)
    venue_pincode = serializers.CharField(source="request_item.request.venue_pincode", read_only=True)
    guest_count = serializers.IntegerField(source="request_item.request.guest_count", read_only=True)
    request_status = serializers.CharField(source="request_item.request.status", read_only=True)
    quantity = serializers.IntegerField(source="request_item.quantity", read_only=True)
    item_notes = serializers.CharField(source="request_item.notes", read_only=True)
    admin_message = serializers.CharField(read_only=True)
    supplier_message = serializers.CharField(read_only=True)
    quoted_price = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True, allow_null=True)
    decline_reason = serializers.CharField(read_only=True)
    customer_decision_status = serializers.CharField(read_only=True)
    customer_decision_deadline = serializers.DateTimeField(read_only=True)
    customer_decided_at = serializers.DateTimeField(read_only=True)
    customer_rejection_reason = serializers.CharField(read_only=True)
    connection = serializers.SerializerMethodField()

    def get_connection(self, lead):
        """Customer contact appears only after admin connects."""
        connection = getattr(lead, "connection", None)
        if connection is None:
            return None
        return {
            "id": connection.id,
            "connected_at": connection.connected_at,
            "agreed_price": str(connection.agreed_price) if connection.agreed_price is not None else None,
            "job_done_at": connection.job_done_at,
            "customer": CustomerContactSerializer(lead.request_item.request).data,
            # The full address is shared only after admin connects.
            "venue_address": lead.request_item.request.venue_address,
            "landmark": lead.request_item.request.landmark,
        }


# ===========================================================================
# Input
# ===========================================================================

class IdInputSerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1)


class PageInputSerializer(serializers.Serializer):
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=20)


def check_venue_type(value):
    """venue_type_id is optional: null is fine, otherwise it must be an active venue type."""
    if value is not None and not VenueType.objects.filter(pk=value, is_active=True).exists():
        raise serializers.ValidationError("Choose an active venue type.")
    return value


class RequestInputSerializer(serializers.Serializer):
    """Customer create (required fields) and update (partial=True)."""

    event_type_id = serializers.IntegerField(min_value=1)
    event_date = serializers.DateField()
    city_id = serializers.IntegerField(min_value=1)
    venue_type_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)  # optional; null clears it
    venue = serializers.CharField(max_length=255, required=False, allow_blank=True)
    venue_address = serializers.CharField(max_length=500, required=False, allow_blank=True)
    landmark = serializers.CharField(max_length=150, required=False, allow_blank=True)
    venue_pincode = serializers.CharField(max_length=6, required=False, allow_blank=True)
    guest_count = serializers.IntegerField(min_value=1, max_value=100000, required=False)
    budget = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0, required=False, allow_null=True)
    notes = serializers.CharField(max_length=3000, required=False, allow_blank=True)

    def validate_event_type_id(self, value):
        if not EventType.objects.filter(pk=value, is_active=True).exists():
            raise serializers.ValidationError("Choose an active event type.")
        return value

    def validate_city_id(self, value):
        if not City.objects.filter(pk=value, is_active=True).exists():
            raise serializers.ValidationError("Choose an active city.")
        return value

    def validate_venue_type_id(self, value):
        return check_venue_type(value)

    def validate_event_date(self, value):
        if value <= timezone.localdate():
            raise serializers.ValidationError("Event date must be in the future.")
        return value

    def validate(self, attrs):
        """The venue pincode must fit the city (checked when either changes)."""
        if "venue_pincode" in attrs or ("city_id" in attrs and self.instance is not None):
            instance = self.instance
            pincode = attrs.get("venue_pincode", instance.venue_pincode if instance else "")
            city_id = attrs.get("city_id", instance.city_id if instance else None)
            city = City.objects.filter(pk=city_id).first() if city_id else None
            cleaned = check_pincode(pincode, city, field="venue_pincode")
            if "venue_pincode" in attrs:
                attrs["venue_pincode"] = cleaned
        return attrs


class CustomerRequestSearchInputSerializer(LocationFilterInputSerializer, PageInputSerializer):
    status = serializers.ChoiceField(choices=EventRequest.Status.choices, required=False)


class ItemAddInputSerializer(serializers.Serializer):
    request_id = serializers.IntegerField(min_value=1)
    category_id = serializers.IntegerField(min_value=1)
    preferred_listing_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    preferred_listing_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, allow_empty=False, max_length=20
    )
    quantity = serializers.IntegerField(min_value=1, max_value=1000, required=False, default=1)
    notes = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")

    def validate_category_id(self, value):
        if not Category.objects.filter(pk=value, is_active=True).exists():
            raise serializers.ValidationError("Choose an active category.")
        return value


class ItemUpdateInputSerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1)
    preferred_listing_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    preferred_listing_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, allow_empty=False, max_length=20
    )
    quantity = serializers.IntegerField(min_value=1, max_value=1000, required=False)
    notes = serializers.CharField(max_length=1000, required=False, allow_blank=True)


class SubmitRequestInputSerializer(IdInputSerializer):
    acknowledge_sequential = serializers.BooleanField(required=False, default=False)


class CustomerLeadDecisionInputSerializer(serializers.Serializer):
    lead_id = serializers.IntegerField(min_value=1)
    decision = serializers.ChoiceField(choices=["ACCEPT", "REJECT"])
    reason = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")


class ReasonInputSerializer(IdInputSerializer):
    reason = serializers.CharField(max_length=1000)


class AdminRequestSearchInputSerializer(LocationFilterInputSerializer, PageInputSerializer):
    status = serializers.ChoiceField(choices=EventRequest.Status.choices, required=False)
    event_type_id = serializers.IntegerField(min_value=1, required=False)
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)
    assigned_to_id = serializers.IntegerField(min_value=1, required=False)
    unassigned = serializers.BooleanField(required=False, default=False)
    search = serializers.CharField(max_length=100, required=False, allow_blank=True)


class AdminRequestUpdateInputSerializer(serializers.Serializer):
    """Reschedule or correct details after submit."""

    id = serializers.IntegerField(min_value=1)
    event_date = serializers.DateField(required=False)
    venue_type_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)  # null clears it
    venue = serializers.CharField(max_length=255, required=False, allow_blank=True)
    venue_address = serializers.CharField(max_length=500, required=False, allow_blank=True)
    landmark = serializers.CharField(max_length=150, required=False, allow_blank=True)
    venue_pincode = serializers.CharField(max_length=6, required=False, allow_blank=True)
    guest_count = serializers.IntegerField(min_value=1, max_value=100000, required=False)
    note = serializers.CharField(max_length=1000)

    def validate_venue_type_id(self, value):
        return check_venue_type(value)

    def validate_event_date(self, value):
        if value <= timezone.localdate():
            raise serializers.ValidationError("Event date must be in the future.")
        return value


class AssignInputSerializer(IdInputSerializer):
    admin_id = serializers.IntegerField(min_value=1, allow_null=True)


class NoteInputSerializer(IdInputSerializer):
    text = serializers.CharField(max_length=3000)


class ChangeStatusInputSerializer(IdInputSerializer):
    status = serializers.ChoiceField(choices=EventRequest.Status.choices)
    note = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")


class ItemIdInputSerializer(serializers.Serializer):
    item_id = serializers.IntegerField(min_value=1)


class SendLeadsInputSerializer(ItemIdInputSerializer):
    listing_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=20)
    message = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")

    def validate_listing_ids(self, value):
        return list(dict.fromkeys(value))


class ConnectInputSerializer(serializers.Serializer):
    lead_id = serializers.IntegerField(min_value=1)
    agreed_price = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0, required=False, allow_null=True)
    platform_fee = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0, required=False, allow_null=True)


class SupplierLeadSearchInputSerializer(LocationFilterInputSerializer, PageInputSerializer):
    status = serializers.ChoiceField(choices=Lead.Status.choices, required=False)


class AcceptInputSerializer(IdInputSerializer):
    message = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")


class QuoteInputSerializer(IdInputSerializer):
    quoted_price = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0)
    message = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")
