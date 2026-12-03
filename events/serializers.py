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
    sort_order = serializers.IntegerField(read_only=True)


class EventTypeSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    icon = serializers.CharField(read_only=True)
    sort_order = serializers.IntegerField(read_only=True)


class StateSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    code = serializers.CharField(read_only=True)
    gst_code = serializers.CharField(read_only=True)


class CitySerializer(serializers.Serializer):
    """state = the state's name (kept as text for the apps), plus its id and code."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    state = serializers.CharField(source="state.name", read_only=True)
    state_id = serializers.IntegerField(read_only=True)
    state_code = serializers.CharField(source="state.code", read_only=True)


class PincodeSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    pincode = serializers.CharField(source="code", read_only=True)
    area_name = serializers.CharField(read_only=True)
    city_id = serializers.IntegerField(read_only=True)
    city = serializers.CharField(source="city.name", read_only=True)
    state_id = serializers.IntegerField(source="city.state_id", read_only=True)
    state = serializers.CharField(source="city.state.name", read_only=True)
    state_code = serializers.CharField(source="city.state.code", read_only=True)


class AdminCategorySerializer(CategorySerializer):
    is_active = serializers.BooleanField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)


class AdminEventTypeSerializer(EventTypeSerializer):
    is_active = serializers.BooleanField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)


class AdminCitySerializer(CitySerializer):
    is_active = serializers.BooleanField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)


class AdminStateSerializer(StateSerializer):
    is_active = serializers.BooleanField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)


class AdminPincodeSerializer(PincodeSerializer):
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
    sort_order = serializers.IntegerField(min_value=0, required=False)
    is_active = serializers.BooleanField(required=False)

    def validate_name(self, value):
        return value.strip()


class EventTypeInputSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    icon = serializers.CharField(max_length=100, required=False, allow_blank=True)
    sort_order = serializers.IntegerField(min_value=0, required=False)
    is_active = serializers.BooleanField(required=False)

    def validate_name(self, value):
        return value.strip()


class CityInputSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    state_id = serializers.IntegerField(min_value=1)
    is_active = serializers.BooleanField(required=False)

    def validate_name(self, value):
        return value.strip()

    def validate_state_id(self, value):
        from .models import State

        if not State.objects.filter(pk=value).exists():
            raise serializers.ValidationError("State not found.")
        return value


class StateInputSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    code = serializers.CharField(max_length=5)
    gst_code = serializers.RegexField(r"^[0-9]{2}$", required=False, allow_blank=True,
                                      error_messages={"invalid": "Use the 2-digit GST state code, e.g. 27."})
    is_active = serializers.BooleanField(required=False)

    def validate_name(self, value):
        return value.strip()

    def validate_code(self, value):
        return value.strip().upper()


class PincodeInputSerializer(serializers.Serializer):
    code = serializers.RegexField(r"^[1-9][0-9]{5}$", error_messages={"invalid": "Enter a valid 6-digit pincode."})
    city_id = serializers.IntegerField(min_value=1)
    area_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)

    def validate_city_id(self, value):
        from .models import City

        if not City.objects.filter(pk=value).exists():
            raise serializers.ValidationError("City not found.")
        return value

    def validate_area_name(self, value):
        return value.strip()


class CitySearchInputSerializer(serializers.Serializer):
    """Public dropdown: cities of a state. page_size up to 500 for one-shot dropdowns."""

    state_id = serializers.IntegerField(required=False, min_value=1)
    search = serializers.CharField(max_length=100, required=False, allow_blank=True)
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=500, default=100)


class AdminCitySearchInputSerializer(CitySearchInputSerializer):
    is_active = serializers.BooleanField(required=False, allow_null=True, default=None)


class PincodeLookupInputSerializer(serializers.Serializer):
    pincode = serializers.RegexField(r"^[1-9][0-9]{5}$", error_messages={"invalid": "Enter a valid 6-digit pincode."})


class AdminPincodeSearchInputSerializer(serializers.Serializer):
    pincode = serializers.CharField(max_length=6, required=False, allow_blank=True)  # full or first digits
    state_id = serializers.IntegerField(required=False, min_value=1)
    city_id = serializers.IntegerField(required=False, min_value=1)
    search = serializers.CharField(max_length=100, required=False, allow_blank=True)  # area name
    is_active = serializers.BooleanField(required=False, allow_null=True, default=None)
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=20)


class BulkInsertInputSerializer(serializers.Serializer):
    """JSON bulk insert: {"rows": [{...}, ...], "dry_run": false}. Same columns as the CSV."""

    rows = serializers.ListField(child=serializers.DictField(), allow_empty=False)
    dry_run = serializers.BooleanField(required=False, default=False)


class CsvUploadInputSerializer(serializers.Serializer):
    """multipart/form-data: file (.csv) + dry_run (optional)."""

    file = serializers.FileField()
    dry_run = serializers.BooleanField(required=False, default=False)


class IdInputSerializer(serializers.Serializer):
    """{"id": 4} - used by detail and delete APIs."""

    id = serializers.IntegerField(min_value=1)

