"""Plain serializers for support tickets."""
from rest_framework import serializers

from common.storage.s3 import file_url

from .models import Ticket


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

class TicketMessageSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    is_staff = serializers.BooleanField(read_only=True)
    author_name = serializers.SerializerMethodField()
    text = serializers.CharField(read_only=True)
    attachment = serializers.SerializerMethodField()
    attachment_url = serializers.SerializerMethodField()
    attachment_name = serializers.CharField(read_only=True)
    attachment_type = serializers.CharField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)

    def get_author_name(self, message):
        if message.is_staff:
            return "Support team"
        user = message.author
        return (user.get_full_name() or user.email) if user else ""

    def get_attachment(self, message):
        return message.attachment.name or None

    def get_attachment_url(self, message):
        return file_url(message.attachment, self.context.get("request"))


class TicketCardSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    subject = serializers.CharField(read_only=True)
    category = serializers.CharField(read_only=True)
    status = serializers.CharField(read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    priority = serializers.CharField(read_only=True)
    request_id = serializers.IntegerField(read_only=True, allow_null=True)
    review_id = serializers.IntegerField(read_only=True, allow_null=True)
    last_message_at = serializers.DateTimeField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)


class TicketDetailSerializer(TicketCardSerializer):
    resolved_at = serializers.DateTimeField(read_only=True)
    closed_at = serializers.DateTimeField(read_only=True)
    messages = TicketMessageSerializer(many=True, read_only=True)


class AdminTicketCardSerializer(TicketCardSerializer):
    role = serializers.CharField(read_only=True)
    user_id = serializers.IntegerField(read_only=True)
    user_email = serializers.EmailField(source="user.email", read_only=True)
    assigned_to_id = serializers.IntegerField(read_only=True, allow_null=True)
    assigned_to_email = serializers.EmailField(source="assigned_to.email", read_only=True, default=None)
    first_staff_reply_at = serializers.DateTimeField(read_only=True)


class AdminTicketDetailSerializer(AdminTicketCardSerializer):
    user_phone = serializers.CharField(source="user.phone", read_only=True)
    resolved_at = serializers.DateTimeField(read_only=True)
    closed_at = serializers.DateTimeField(read_only=True)
    messages = TicketMessageSerializer(many=True, read_only=True)


# ---------------------------------------------------------------------------
# Input
# ---------------------------------------------------------------------------

class IdInputSerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1)


class TicketCreateInputSerializer(serializers.Serializer):
    """JSON, or multipart/form-data when sending a file."""

    subject = serializers.CharField(max_length=150)
    category = serializers.ChoiceField(choices=Ticket.Category.choices)
    message = serializers.CharField(max_length=5000)
    request_id = serializers.IntegerField(required=False, min_value=1, allow_null=True)
    attachment = serializers.FileField(required=False, allow_null=True)


class TicketReplyInputSerializer(IdInputSerializer):
    message = serializers.CharField(max_length=5000)
    attachment = serializers.FileField(required=False, allow_null=True)


class TicketSearchInputSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Ticket.Status.choices, required=False)
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=20)


class AdminTicketSearchInputSerializer(TicketSearchInputSerializer):
    OPEN = "OPEN_ANY"  # OPEN + IN_PROGRESS + WAITING_FOR_USER

    status = serializers.ChoiceField(choices=[*Ticket.Status.values, OPEN], required=False)
    category = serializers.ChoiceField(choices=Ticket.Category.choices, required=False)
    role = serializers.ChoiceField(choices=("CUSTOMER", "SUPPLIER"), required=False)
    priority = serializers.ChoiceField(choices=Ticket.Priority.choices, required=False)
    assigned_to_id = serializers.IntegerField(required=False, min_value=1)
    unassigned = serializers.BooleanField(required=False, default=False)
    user_id = serializers.IntegerField(required=False, min_value=1)
    request_id = serializers.IntegerField(required=False, min_value=1)
    search = serializers.CharField(max_length=100, required=False, allow_blank=True)
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)


class AdminTicketReplyInputSerializer(TicketReplyInputSerializer):
    # Status after the reply. Default: waiting for the user's answer.
    status = serializers.ChoiceField(
        choices=[Ticket.Status.IN_PROGRESS, Ticket.Status.WAITING_FOR_USER, Ticket.Status.RESOLVED],
        required=False, default=Ticket.Status.WAITING_FOR_USER,
    )


class AdminTicketAssignInputSerializer(IdInputSerializer):
    admin_id = serializers.IntegerField(min_value=1, allow_null=True)
    priority = serializers.ChoiceField(choices=Ticket.Priority.choices, required=False)


class AdminTicketStatusInputSerializer(IdInputSerializer):
    status = serializers.ChoiceField(choices=Ticket.Status.choices)
    note = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")
