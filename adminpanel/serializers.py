from rest_framework import serializers


class AuditLogSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    actor_id = serializers.IntegerField(read_only=True, allow_null=True)
    actor_email = serializers.EmailField(source="actor.email", read_only=True, default=None)
    action = serializers.CharField(read_only=True)
    target_type = serializers.CharField(read_only=True)
    target_id = serializers.CharField(read_only=True)
    reason = serializers.CharField(read_only=True)
    before = serializers.JSONField(read_only=True)
    after = serializers.JSONField(read_only=True)
    ip_address = serializers.CharField(read_only=True, allow_null=True)
    created_at = serializers.DateTimeField(read_only=True)


class AuditLogSearchInputSerializer(serializers.Serializer):
    action = serializers.CharField(max_length=60, required=False, allow_blank=True)
    target_type = serializers.CharField(max_length=60, required=False, allow_blank=True)
    target_id = serializers.CharField(max_length=40, required=False, allow_blank=True)
    actor_id = serializers.IntegerField(required=False, min_value=1)
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=20)


class DateRangeInputSerializer(serializers.Serializer):
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)

    def validate(self, data):
        if data.get("date_from") and data.get("date_to") and data["date_from"] > data["date_to"]:
            raise serializers.ValidationError({"date_to": ["Must be on or after date_from."]})
        return data


class RevenueReportInputSerializer(DateRangeInputSerializer):
    group_by = serializers.ChoiceField(choices=("day", "month"), required=False, default="month")


class SupplierReportInputSerializer(DateRangeInputSerializer):
    limit = serializers.IntegerField(required=False, min_value=1, max_value=200, default=50)


class ExportInputSerializer(DateRangeInputSerializer):
    """Filters for CSV exports. Which ones are used depends on the export (see ui_instructions)."""

    status = serializers.CharField(max_length=30, required=False, allow_blank=True)
    role = serializers.ChoiceField(choices=("CUSTOMER", "SUPPLIER", "ADMIN"), required=False)
