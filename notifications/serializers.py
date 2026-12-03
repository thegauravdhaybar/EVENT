"""Plain serializers for notifications."""
from rest_framework import serializers

from .models import DeviceToken


class NotificationSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    kind = serializers.CharField(read_only=True)
    title = serializers.CharField(read_only=True)
    body = serializers.CharField(read_only=True)
    data = serializers.JSONField(read_only=True)
    is_read = serializers.BooleanField(read_only=True)
    read_at = serializers.DateTimeField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)


class NotificationSearchInputSerializer(serializers.Serializer):
    is_read = serializers.BooleanField(required=False, allow_null=True, default=None)
    kind = serializers.CharField(max_length=40, required=False, allow_blank=True)
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=20)


class IdsOrAllInputSerializer(serializers.Serializer):
    """{"ids": [1, 2]}  or  {"all": true}"""

    ids = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False, max_length=200)
    all = serializers.BooleanField(required=False, default=False)

    def validate(self, data):
        if not data.get("all") and not data.get("ids"):
            raise serializers.ValidationError("Send ids: [..] or all: true.")
        return data


MarkReadInputSerializer = IdsOrAllInputSerializer


class DeviceRegisterInputSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=255)
    platform = serializers.ChoiceField(choices=DeviceToken.Platform.choices)


class DeviceUnregisterInputSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=255)


class BroadcastInputSerializer(serializers.Serializer):
    AUDIENCE = ("ALL", "SUPPLIER", "CUSTOMER")

    audience = serializers.ChoiceField(choices=AUDIENCE)
    title = serializers.CharField(max_length=150)
    body = serializers.CharField(max_length=3000)
    send_email = serializers.BooleanField(required=False, default=False)
