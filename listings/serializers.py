"""Plain serializers for listings."""
from rest_framework import serializers

from common.storage.s3 import file_url
from events.models import Category, City, EventType

from .models import Listing


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

class MediaSerializer(serializers.Serializer):
    """file = stored path, file_url = temporary link (never saved)."""

    id = serializers.IntegerField(read_only=True)
    media_type = serializers.CharField(read_only=True)
    file = serializers.CharField(source="file.name", read_only=True)
    file_url = serializers.SerializerMethodField()
    content_type = serializers.CharField(read_only=True)
    size_bytes = serializers.IntegerField(read_only=True)
    caption = serializers.CharField(read_only=True)
    sort_order = serializers.IntegerField(read_only=True)
    is_cover = serializers.BooleanField(read_only=True)

    def get_file_url(self, media):
        return file_url(media.file, self.context.get("request"))


class NamedItemSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)


class CitySerializer(NamedItemSerializer):
    state = serializers.CharField(read_only=True)


class ListingCardSerializer(serializers.Serializer):
    """Short version for lists: no description, only the cover photo."""

    id = serializers.IntegerField(read_only=True)
    title = serializers.CharField(read_only=True)
    category = NamedItemSerializer(read_only=True)
    price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    price_unit = serializers.CharField(read_only=True)
    status = serializers.CharField(read_only=True)
    cover = serializers.SerializerMethodField()
    created_at = serializers.DateTimeField(read_only=True)

    def get_cover(self, listing):
        # Uses prefetched media, so lists do not run one query per listing.
        for media in listing.media.all():
            if media.is_cover:
                return MediaSerializer(media, context=self.context).data
        return None


class ListingDetailSerializer(ListingCardSerializer):
    description = serializers.CharField(read_only=True)
    event_types = NamedItemSerializer(many=True, read_only=True)
    cities = CitySerializer(many=True, read_only=True)
    media = MediaSerializer(many=True, read_only=True)
    status_reason = serializers.CharField(read_only=True)
    submitted_at = serializers.DateTimeField(read_only=True)
    reviewed_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)


class AdminListingCardSerializer(ListingCardSerializer):
    supplier_id = serializers.IntegerField(read_only=True)
    business_name = serializers.CharField(source="supplier.business_name", read_only=True)
    submitted_at = serializers.DateTimeField(read_only=True)


class AdminListingDetailSerializer(ListingDetailSerializer):
    supplier_id = serializers.IntegerField(read_only=True)
    business_name = serializers.CharField(source="supplier.business_name", read_only=True)
    supplier_email = serializers.EmailField(source="supplier.user.email", read_only=True)
    supplier_status = serializers.CharField(source="supplier.approval_status", read_only=True)
    reviewed_by_email = serializers.EmailField(source="reviewed_by.email", read_only=True, default=None)


class PublicSupplierSerializer(serializers.Serializer):
    """What customers see about a supplier. No email or phone (shared after admin connects)."""

    id = serializers.IntegerField(read_only=True)
    business_name = serializers.CharField(read_only=True)
    city = serializers.CharField(read_only=True)
    about = serializers.CharField(read_only=True)
    photo = serializers.SerializerMethodField()
    photo_url = serializers.SerializerMethodField()

    def get_photo(self, supplier):
        return supplier.user.photo.name or None

    def get_photo_url(self, supplier):
        return file_url(supplier.user.photo, self.context.get("request"))


class PublicListingCardSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    title = serializers.CharField(read_only=True)
    category = NamedItemSerializer(read_only=True)
    price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    price_unit = serializers.CharField(read_only=True)
    business_name = serializers.CharField(source="supplier.business_name", read_only=True)
    supplier_city = serializers.CharField(source="supplier.city", read_only=True)
    cover = serializers.SerializerMethodField()
    # Stars of the supplier (visible reviews). Filled by reviews.services.with_supplier_rating().
    rating_average = serializers.SerializerMethodField()
    rating_count = serializers.SerializerMethodField()

    def get_cover(self, listing):
        for media in listing.media.all():
            if media.is_cover:
                return MediaSerializer(media, context=self.context).data
        return None

    def get_rating_average(self, listing):
        value = getattr(listing, "rating_average", None)
        return round(float(value), 1) if value is not None else None

    def get_rating_count(self, listing):
        return getattr(listing, "rating_count", 0) or 0


class PublicListingDetailSerializer(PublicListingCardSerializer):
    description = serializers.CharField(read_only=True)
    event_types = NamedItemSerializer(many=True, read_only=True)
    cities = CitySerializer(many=True, read_only=True)
    media = MediaSerializer(many=True, read_only=True)
    supplier = PublicSupplierSerializer(read_only=True)


# ---------------------------------------------------------------------------
# Input
# ---------------------------------------------------------------------------

class IdInputSerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1)


class ListingInputSerializer(serializers.Serializer):
    """Supplier create (required fields) and update (partial=True)."""

    category_id = serializers.IntegerField(min_value=1)
    title = serializers.CharField(max_length=150)
    description = serializers.CharField(max_length=5000, required=False, allow_blank=True)
    price = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=0)
    price_unit = serializers.ChoiceField(choices=Listing.PriceUnit.choices, required=False)
    event_type_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, max_length=50
    )
    city_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, max_length=100
    )

    def validate_title(self, value):
        return value.strip()

    def validate_category_id(self, value):
        if not Category.objects.filter(pk=value, is_active=True).exists():
            raise serializers.ValidationError("Choose an active category.")
        return value

    def validate_event_type_ids(self, value):
        value = list(dict.fromkeys(value))
        if EventType.objects.filter(pk__in=value, is_active=True).count() != len(value):
            raise serializers.ValidationError("One or more event types are not valid.")
        return value

    def validate_city_ids(self, value):
        value = list(dict.fromkeys(value))
        if City.objects.filter(pk__in=value, is_active=True).count() != len(value):
            raise serializers.ValidationError("One or more cities are not valid.")
        return value


class MySearchInputSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Listing.Status.choices, required=False)
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=20)


class MediaUploadInputSerializer(serializers.Serializer):
    """multipart/form-data: listing_id + file (+ caption)."""

    listing_id = serializers.IntegerField(min_value=1)
    file = serializers.FileField()
    caption = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class MediaReorderInputSerializer(serializers.Serializer):
    listing_id = serializers.IntegerField(min_value=1)
    media_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=50)


class AdminListingSearchInputSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Listing.Status.choices, required=False)
    supplier_id = serializers.IntegerField(min_value=1, required=False)
    category_id = serializers.IntegerField(min_value=1, required=False)
    city_id = serializers.IntegerField(min_value=1, required=False)
    search = serializers.CharField(max_length=100, required=False, allow_blank=True)
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=20)


class OptionalReasonInputSerializer(IdInputSerializer):
    reason = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")


class RequiredReasonInputSerializer(IdInputSerializer):
    reason = serializers.CharField(max_length=1000)


class BrowseSearchInputSerializer(serializers.Serializer):
    class Sort:
        CHOICES = (("newest", "Newest first"), ("price_low", "Price low to high"), ("price_high", "Price high to low"))

    category_id = serializers.IntegerField(min_value=1, required=False)
    city_id = serializers.IntegerField(min_value=1, required=False)
    event_type_id = serializers.IntegerField(min_value=1, required=False)
    min_price = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=0, required=False)
    max_price = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=0, required=False)
    search = serializers.CharField(max_length=100, required=False, allow_blank=True)
    sort = serializers.ChoiceField(choices=Sort.CHOICES, required=False, default="newest")
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=50, default=20)

    def validate(self, attrs):
        low, high = attrs.get("min_price"), attrs.get("max_price")
        if low is not None and high is not None and low > high:
            raise serializers.ValidationError({"max_price": ["max_price must be more than min_price."]})
        return attrs
