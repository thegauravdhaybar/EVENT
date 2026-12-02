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
