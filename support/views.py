"""
Support ticket APIs.

#A = admin   #S = supplier   #C = customer
Customers and suppliers use the same view classes under their own URL prefix
(customer/support/..., supplier/support/...), set in urls.py. Every user only
ever sees their own tickets. Admin sees all of them.

Send a file with multipart/form-data (field "attachment"); otherwise JSON.
"""
import math

from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from adminpanel.reports import in_date_range
from adminpanel.services import log_action
from common.permissions import IsAdmin
from event_requests.models import EventRequest

from . import services
from .models import Ticket
from .serializers import (
    AdminTicketAssignInputSerializer,
    AdminTicketCardSerializer,
    AdminTicketDetailSerializer,
    AdminTicketReplyInputSerializer,
    AdminTicketSearchInputSerializer,
    AdminTicketStatusInputSerializer,
    IdInputSerializer,
    TicketCardSerializer,
    TicketCreateInputSerializer,
    TicketDetailSerializer,
    TicketReplyInputSerializer,
    TicketSearchInputSerializer,
)


def page_response(queryset, serializer_class, filters, request):
    page, page_size = filters["page"], filters["page_size"]
    total = queryset.count()
    start = (page - 1) * page_size
    return Response({
        "count": total,
        "page": page,
        "page_size": page_size,
        "total_pages": math.ceil(total / page_size),
        "results": serializer_class(queryset[start:start + page_size], many=True, context={"request": request}).data,
    })


def ticket_queryset():
    return Ticket.objects.select_related("user", "assigned_to").prefetch_related("messages__author")


def my_tickets(request, role):
    """
    The logged in user's tickets for one side of the app. A supplier is also a
    customer: tickets opened from the customer view stay there, and tickets
    opened from the supplier view stay there.
    """
    tickets = Ticket.objects.filter(user=request.user)
    return tickets.filter(role=role) if role else tickets


def get_my_ticket(request, ticket_id, role=None):
    """A ticket of the logged in user. Other users' tickets give 404."""
    return get_object_or_404(ticket_queryset().filter(role=role) if role else ticket_queryset(),
                             pk=ticket_id, user=request.user)


def my_detail(request, ticket_id, status_code=status.HTTP_200_OK, role=None):
    ticket = get_my_ticket(request, ticket_id, role)
    return Response(TicketDetailSerializer(ticket, context={"request": request}).data, status=status_code)


def related_request(user, request_id, role):
    """The event request a ticket is about. Customer view: their own. Supplier view: one they got a lead for."""
    if not request_id:
        return None
    if role == User.Role.CUSTOMER:
        found = EventRequest.objects.filter(pk=request_id, customer=user).first()
    else:
        found = EventRequest.objects.filter(pk=request_id, items__leads__supplier__user=user).distinct().first()
    if found is None:
        raise services.error("Event request not found.", "request_id")
    return found


# ===========================================================================
# Customer and supplier: my tickets  (#C #S)
# urls.py sets ticket_role ("CUSTOMER" or "SUPPLIER") from the URL prefix.
# ===========================================================================

class MyTicketAPIView(APIView):
    ticket_role = None


class TicketCreateAPIView(MyTicketAPIView):
    """
    #C #S  POST .../support/tickets/create/
           {"subject", "category", "message", "request_id"?, "attachment"? (file)}
    """

    throttle_scope = "support"

    def post(self, request):
        serializer = TicketCreateInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        ticket = services.open_ticket(
            request.user,
            subject=data["subject"],
            category=data["category"],
            message=data["message"],
            request=related_request(request.user, data.get("request_id"), self.ticket_role),
            attachment=data.get("attachment"),
            role=self.ticket_role,
        )
        return my_detail(request, ticket.pk, status.HTTP_201_CREATED, self.ticket_role)


class TicketSearchAPIView(MyTicketAPIView):
    """#C #S  POST .../support/tickets/search/  {"status"?, "page", "page_size"}  -> newest activity first"""

    def post(self, request):
        serializer = TicketSearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data
        services.auto_close_resolved_tickets()  # statuses up to date on read

        tickets = my_tickets(request, self.ticket_role)
        if filters.get("status"):
            tickets = tickets.filter(status=filters["status"])
        return page_response(tickets, TicketCardSerializer, filters, request)


class TicketDetailAPIView(MyTicketAPIView):
    """#C #S  POST .../support/tickets/detail/  {"id"}  -> ticket + all messages (oldest first)"""

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.auto_close_resolved_tickets()
        return my_detail(request, serializer.validated_data["id"], role=self.ticket_role)


class TicketReplyAPIView(MyTicketAPIView):
    """#C #S  POST .../support/tickets/reply/  {"id", "message", "attachment"? (file)}  (409 if CLOSED)"""

    throttle_scope = "support"

    def post(self, request):
        serializer = TicketReplyInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        ticket = get_my_ticket(request, data["id"], self.ticket_role)
        if ticket.status == Ticket.Status.CLOSED:
            return Response(
                {"message": "This ticket is closed. Please open a new ticket.", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )
        services.user_reply(ticket, user=request.user, text=data["message"], attachment=data.get("attachment"))
        return my_detail(request, ticket.pk, role=self.ticket_role)


class TicketCloseAPIView(MyTicketAPIView):
    """#C #S  POST .../support/tickets/close/  {"id"}  -> my problem is solved"""

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ticket = get_my_ticket(request, serializer.validated_data["id"], self.ticket_role)
        if ticket.status == Ticket.Status.CLOSED:
            return Response({"message": "This ticket is already closed.", "errors": {}}, status=status.HTTP_409_CONFLICT)
        services.user_close(ticket)
        return my_detail(request, ticket.pk, role=self.ticket_role)


# ===========================================================================
# Admin  (#A)
# ===========================================================================

def admin_detail(request, ticket_id):
    ticket = get_object_or_404(ticket_queryset(), pk=ticket_id)
    return Response(AdminTicketDetailSerializer(ticket, context={"request": request}).data)


class AdminTicketSearchAPIView(APIView):
    """
    #A  POST /api/v1/admin/support/tickets/search/
        {"status" (or "OPEN_ANY"), "category", "role", "priority", "assigned_to_id", "unassigned",
         "user_id", "request_id", "search", "date_from", "date_to", "page", "page_size"}  (all optional)
    """

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = AdminTicketSearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data
        services.auto_close_resolved_tickets()

        tickets = Ticket.objects.select_related("user", "assigned_to")
        if filters.get("status") == AdminTicketSearchInputSerializer.OPEN:
            tickets = tickets.filter(status__in=services.OPEN_STATUSES)
        elif filters.get("status"):
            tickets = tickets.filter(status=filters["status"])
        for field in ("category", "role", "priority", "assigned_to_id", "user_id", "request_id"):
            if filters.get(field):
                tickets = tickets.filter(**{field: filters[field]})
        if filters["unassigned"]:
            tickets = tickets.filter(assigned_to__isnull=True)
        if filters.get("search"):
            text = filters["search"].strip().lstrip("#")
            query = Q(subject__icontains=text) | Q(user__email__icontains=text)
            if text.isdigit():
                query |= Q(pk=int(text))
            tickets = tickets.filter(query)
        tickets = in_date_range(tickets, "created_at", filters.get("date_from"), filters.get("date_to"))
        return page_response(tickets, AdminTicketCardSerializer, filters, request)


class AdminTicketDetailAPIView(APIView):
    """#A  POST /api/v1/admin/support/tickets/detail/  {"id"}  -> ticket, user, all messages"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return admin_detail(request, serializer.validated_data["id"])


class AdminTicketReplyAPIView(APIView):
    """
    #A  POST /api/v1/admin/support/tickets/reply/
        {"id", "message", "attachment"? (file), "status"?: "IN_PROGRESS|WAITING_FOR_USER|RESOLVED"}
    The user gets a notification. Default status after a reply: WAITING_FOR_USER.
    """

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = AdminTicketReplyInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        ticket = get_object_or_404(Ticket.objects.select_related("user"), pk=data["id"])
        if ticket.status == Ticket.Status.CLOSED:
            return Response({"message": "This ticket is closed.", "errors": {}}, status=status.HTTP_409_CONFLICT)
        before = {"status": ticket.status}
        services.staff_reply(
            ticket, admin_user=request.user, text=data["message"],
            attachment=data.get("attachment"), new_status=data["status"],
        )
        log_action(request, action="ticket.reply", target=ticket, before=before, after={"status": ticket.status})
        return admin_detail(request, ticket.pk)


class AdminTicketAssignAPIView(APIView):
    """#A  POST /api/v1/admin/support/tickets/assign/  {"id", "admin_id" (null = unassign), "priority"?}"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = AdminTicketAssignInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        ticket = get_object_or_404(Ticket, pk=data["id"])
        admin_user = None
        if data["admin_id"] is not None:
            admin_user = get_object_or_404(User, pk=data["admin_id"], role=User.Role.ADMIN, is_active=True)

        before = {"assigned_to_id": ticket.assigned_to_id, "priority": ticket.priority}
        ticket.assigned_to = admin_user
        if data.get("priority"):
            ticket.priority = data["priority"]
        ticket.save(update_fields=["assigned_to", "priority", "updated_at"])
        log_action(
            request, action="ticket.assign", target=ticket, before=before,
            after={"assigned_to_id": ticket.assigned_to_id, "priority": ticket.priority},
        )
        if admin_user is not None and admin_user.pk != request.user.pk:
            from notifications.services import notify

            notify(admin_user, kind="ticket.assigned", title=f"Ticket #{ticket.pk} was assigned to you",
                   body=ticket.subject, data={"ticket_id": ticket.pk}, email=False)
        return admin_detail(request, ticket.pk)


class AdminTicketChangeStatusAPIView(APIView):
    """
    #A  POST /api/v1/admin/support/tickets/change-status/  {"id", "status", "note"?}
    Any status except from CLOSED (final). The user gets a notification with the note.
    """

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = AdminTicketStatusInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        ticket = get_object_or_404(Ticket.objects.select_related("user"), pk=data["id"])
        if ticket.status == Ticket.Status.CLOSED:
            return Response({"message": "This ticket is closed.", "errors": {}}, status=status.HTTP_409_CONFLICT)
        before = {"status": ticket.status}
        services.change_status(ticket, new_status=data["status"], note=data["note"])
        log_action(request, action="ticket.status", target=ticket, before=before,
                   after={"status": ticket.status}, reason=data["note"])
        return admin_detail(request, ticket.pk)
