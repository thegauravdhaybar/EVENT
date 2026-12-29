"""Plain serializers for catalog master data."""
from rest_framework import serializers


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

class CategorySerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)
    icon = serializers.CharField(read_only=True)
    image_url = serializers.SerializerMethodField()
    sort_order = serializers.IntegerField(read_only=True)

    def get_image_url(self, category):
        img = getattr(category, "image", None)
        if not img:
            return None
        request = self.context.get("request")
        url = img.url
        return request.build_absolute_uri(url) if request else url


class EventTypeSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    icon = serializers.CharField(read_only=True)
    image_url = serializers.SerializerMethodField()
    sort_order = serializers.IntegerField(read_only=True)

    def get_image_url(self, category):
        img = getattr(category, "image", None)
        if not img:
            return None
        request = self.context.get("request")
        url = img.url
        return request.build_absolute_uri(url) if request else url


class VenueTypeSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    icon = serializers.CharField(read_only=True)
    image_url = serializers.SerializerMethodField()
    sort_order = serializers.IntegerField(read_only=True)

    def get_image_url(self, category):
        img = getattr(category, "image", None)
        if not img:
            return None
        request = self.context.get("request")
        url = img.url
        return request.build_absolute_uri(url) if request else url


class AdminCategorySerializer(CategorySerializer):
    is_active = serializers.BooleanField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)


class AdminEventTypeSerializer(EventTypeSerializer):
    is_active = serializers.BooleanField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)


class AdminVenueTypeSerializer(VenueTypeSerializer):
    is_active = serializers.BooleanField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)


# ---------------------------------------------------------------------------
# Input (admin create / update). PATCH uses partial=True.
# ---------------------------------------------------------------------------

class CategoryInputSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    icon = serializers.CharField(max_length=100, required=False, allow_blank=True)
    image = serializers.FileField(required=False, allow_null=True)
    remove_image = serializers.BooleanField(required=False, default=False)
    sort_order = serializers.IntegerField(min_value=0, required=False)
    is_active = serializers.BooleanField(required=False)

    def validate_name(self, value):
        return value.strip()

    def validate_image(self, value):
        if value is None:
            return value
        ext = value.name.rsplit(".", 1)[-1].lower() if "." in value.name else ""
        if ext not in {"jpg", "jpeg", "png", "webp"}:
            raise serializers.ValidationError("Only JPG, JPEG, PNG, and WEBP images are allowed.")
        if value.size > 5 * 1024 * 1024:
            raise serializers.ValidationError("Image size must not exceed 5 MB.")
        return value


class EventTypeInputSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    icon = serializers.CharField(max_length=100, required=False, allow_blank=True)
    image = serializers.FileField(required=False, allow_null=True)
    remove_image = serializers.BooleanField(required=False, default=False)
    sort_order = serializers.IntegerField(min_value=0, required=False)
    is_active = serializers.BooleanField(required=False)

    def validate_name(self, value):
        return value.strip()

    def validate_image(self, value):
        if value is None:
            return value
        ext = value.name.rsplit(".", 1)[-1].lower() if "." in value.name else ""
        if ext not in {"jpg", "jpeg", "png", "webp"}:
            raise serializers.ValidationError("Only JPG, JPEG, PNG, and WEBP images are allowed.")
        if value.size > 5 * 1024 * 1024:
            raise serializers.ValidationError("Image size must not exceed 5 MB.")
        return value


class VenueTypeInputSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    icon = serializers.CharField(max_length=100, required=False, allow_blank=True)
    image = serializers.FileField(required=False, allow_null=True)
    remove_image = serializers.BooleanField(required=False, default=False)
    sort_order = serializers.IntegerField(min_value=0, required=False)
    is_active = serializers.BooleanField(required=False)

    def validate_name(self, value):
        return value.strip()

    def validate_image(self, value):
        if value is None:
            return value
        ext = value.name.rsplit(".", 1)[-1].lower() if "." in value.name else ""
        if ext not in {"jpg", "jpeg", "png", "webp"}:
            raise serializers.ValidationError("Only JPG, JPEG, PNG, and WEBP images are allowed.")
        if value.size > 5 * 1024 * 1024:
            raise serializers.ValidationError("Image size must not exceed 5 MB.")
        return value
