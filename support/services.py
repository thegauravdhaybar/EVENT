"""
Support ticket rules. Views stay small and call these functions.
Other apps (reviews) call open_ticket() too.
"""
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from accounts.services import CONTENT_TYPES, check_uploaded_file
from notifications.services import notify, notify_admins

from .models import Ticket, TicketMessage

Status = Ticket.Status

# Statuses where the ticket still needs our team.
OPEN_STATUSES = (Status.OPEN, Status.IN_PROGRESS, Status.WAITING_FOR_USER)
ATTACHMENT_TYPES = ("pdf", "jpg", "png", "webp")


def error(message, field="non_field_errors"):
    return serializers.ValidationError({field: [message]})


def _save_attachment(message, uploaded_file):
    """Check the real file type (magic bytes) and size, then store it as support/t<ticket>_<random>.<ext>."""
    file_type = check_uploaded_file(
        uploaded_file, allowed_types=ATTACHMENT_TYPES, max_mb=settings.SUPPORT_ATTACHMENT_MAX_MB
    )
    message.attachment_name = (uploaded_file.name or "")[:255]
    message.attachment_type = CONTENT_TYPES[file_type]
    message.attachment.save(f"t{message.ticket_id}_{uuid.uuid4().hex[:8]}.{file_type}", uploaded_file, save=False)


def _add_message(ticket, *, author, text, is_staff, attachment=None):
    message = TicketMessage(ticket=ticket, author=author, is_staff=is_staff, text=text)
    if attachment is not None:
        _save_attachment(message, attachment)
    message.save()
    return message


def check_attachment(uploaded_file):
    """Validate before anything is saved, so a bad file never leaves half a ticket."""
    if uploaded_file is not None:
        check_uploaded_file(uploaded_file, allowed_types=ATTACHMENT_TYPES, max_mb=settings.SUPPORT_ATTACHMENT_MAX_MB)


# ---------------------------------------------------------------------------
# Customer / supplier
# ---------------------------------------------------------------------------

def open_ticket(user, *, subject, category, message, request=None, review=None, attachment=None,
                priority=Ticket.Priority.NORMAL, role=None):
    """role: the side of the app the ticket is opened from (CUSTOMER / SUPPLIER). Default: the account's role."""
    role = role or user.role
    check_attachment(attachment)
    now = timezone.now()
    with transaction.atomic():
        ticket = Ticket.objects.create(
            user=user, role=role, subject=subject, category=category, priority=priority,
            request=request, review=review, last_message_at=now,
        )
        _add_message(ticket, author=user, text=message, is_staff=False, attachment=attachment)
    notify_admins(
        kind="ticket.new",
        title=f"New ticket #{ticket.pk}: {subject}"[:150],
        body=f"{user.email} ({role.lower()}) - {Ticket.Category(category).label}",
        data={"ticket_id": ticket.pk},
    )
    return ticket


def user_reply(ticket, *, user, text, attachment=None):
    if ticket.status == Status.CLOSED:
        raise error("This ticket is closed. Please open a new ticket.")
    check_attachment(attachment)
    now = timezone.now()
    with transaction.atomic():
        _add_message(ticket, author=user, text=text, is_staff=False, attachment=attachment)
        ticket.last_message_at = now
        fields = ["last_message_at", "updated_at"]
        if ticket.status in (Status.WAITING_FOR_USER, Status.RESOLVED):
            ticket.status = Status.OPEN  # back to our team
            ticket.resolved_at = None
            fields += ["status", "resolved_at"]
        ticket.save(update_fields=fields)
    title = f"Reply on ticket #{ticket.pk}"
    if ticket.assigned_to_id and ticket.assigned_to.is_active:
        notify(ticket.assigned_to, kind="ticket.user_reply", title=title, body=text[:200],
               data={"ticket_id": ticket.pk}, email=False)
    else:
        notify_admins(kind="ticket.user_reply", title=title, body=text[:200], data={"ticket_id": ticket.pk})
    return ticket


def user_close(ticket):
    if ticket.status == Status.CLOSED:
        raise error("This ticket is already closed.")
    now = timezone.now()
    ticket.status = Status.CLOSED
    ticket.closed_at = now
    ticket.save(update_fields=["status", "closed_at", "updated_at"])
    return ticket


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------

def staff_reply(ticket, *, admin_user, text, attachment=None, new_status=Status.WAITING_FOR_USER):
    if ticket.status == Status.CLOSED:
        raise error("This ticket is closed.")
    check_attachment(attachment)
    now = timezone.now()
    with transaction.atomic():
        _add_message(ticket, author=admin_user, text=text, is_staff=True, attachment=attachment)
        ticket.last_message_at = now
        ticket.first_staff_reply_at = ticket.first_staff_reply_at or now
        if ticket.assigned_to_id is None:
            ticket.assigned_to = admin_user  # whoever answers first owns it
        _set_status(ticket, new_status, now)
        ticket.save()
    notify(
        ticket.user,
        kind="ticket.reply",
        title=f"Our team replied to ticket #{ticket.pk}",
        body=text[:200],
        data={"ticket_id": ticket.pk, "status": ticket.status},
    )
    return ticket


def change_status(ticket, *, new_status, note=""):
    if ticket.status == Status.CLOSED:
        raise error("This ticket is closed.", "status")
    if new_status == ticket.status:
        raise error(f"The ticket is already {new_status}.", "status")
    _set_status(ticket, new_status, timezone.now())
    ticket.save()
    notify(
        ticket.user,
        kind="ticket.status",
        title=f"Ticket #{ticket.pk}: {Status(new_status).label}",
        body=note or "",
        data={"ticket_id": ticket.pk, "status": new_status},
    )
    return ticket


def _set_status(ticket, new_status, now):
    ticket.status = new_status
    if new_status == Status.RESOLVED:
        ticket.resolved_at = now
    elif new_status == Status.CLOSED:
        ticket.closed_at = now
    else:
        ticket.resolved_at = None


def auto_close_resolved_tickets(limit=500):
    """RESOLVED tickets with no new message for SUPPORT_AUTO_CLOSE_DAYS become CLOSED. Returns how many."""
    days = settings.SUPPORT_AUTO_CLOSE_DAYS
    if not days:
        return 0
    cutoff = timezone.now() - timedelta(days=days)
    ids = list(
        Ticket.objects.filter(status=Status.RESOLVED, resolved_at__lte=cutoff, last_message_at__lte=cutoff)
        .values_list("pk", flat=True)[:limit]
    )
    if not ids:
        return 0
    return Ticket.objects.filter(pk__in=ids, status=Status.RESOLVED).update(
        status=Status.CLOSED, closed_at=timezone.now(), updated_at=timezone.now()
    )
