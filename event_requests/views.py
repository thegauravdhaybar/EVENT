"""
Event request APIs.

#A = admin   #S = supplier   #C = customer
Ids are never in the URL; they go in the JSON body.
"""
import math

from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from adminpanel.services import log_action
from common.permissions import IsAdmin, IsCustomer, IsSupplier
from locations.services import check_pincode, filter_by_location

from . import services
from .models import Connection, EventRequest, EventRequestItem, Lead, RequestNote
from .serializers import (
    AcceptInputSerializer,
    AdminRequestCardSerializer,
    AdminRequestDetailSerializer,
    AdminRequestSearchInputSerializer,
    AdminRequestUpdateInputSerializer,
    AssignInputSerializer,
    ChangeStatusInputSerializer,
    ConnectInputSerializer,
    CustomerLeadDecisionInputSerializer,
    CustomerRequestSearchInputSerializer,
    HistorySerializer,
    IdInputSerializer,
    ItemAddInputSerializer,
    ItemIdInputSerializer,
    ItemUpdateInputSerializer,
    NoteInputSerializer,
    QuoteInputSerializer,
    ReasonInputSerializer,
    RequestCardSerializer,
    RequestDetailSerializer,
    RequestInputSerializer,
    SendLeadsInputSerializer,
    SubmitRequestInputSerializer,
    SuggestionSerializer,
    SupplierLeadCardSerializer,
    SupplierLeadDetailSerializer,
    SupplierLeadSearchInputSerializer,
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
        "results": serializer_class(
            queryset[start:start + page_size], many=True, context={"request": request}
        ).data,
    })


def request_queryset():
    """Requests with what the customer screens need."""
    return EventRequest.objects.select_related("event_type", "venue_type", "city__state", "customer").prefetch_related(
        "items__category",
        "items__preferred_listing",
        "items__supplier_preferences__listing__supplier",
        "items__leads__supplier",
        "items__leads__listing",
        "connections__supplier__user",
        "connections__request_item__category",
    )


def admin_request_queryset():
    return request_queryset().select_related("assigned_to", "customer__customer_profile").prefetch_related(
        "items__leads__supplier",
        "items__leads__listing",
        "items__leads__connection",
        "connections__connected_by",
        "admin_notes__author",
        "history",
    )


def lead_queryset():
    return Lead.objects.select_related(
        "listing",
        "request_item__category",
        "request_item__request__event_type",
        "request_item__request__venue_type",
        "request_item__request__city__state",
        "request_item__request__customer__customer_profile",
        "connection",
    )


# ===========================================================================
# Customer: my requests  (#C)
# ===========================================================================

def get_my_request(request, request_id):
    """A request of the logged in customer. Other customers' requests give 404."""
    services.close_past_requests(customer=request.user)  # past event dates close on read
    return get_object_or_404(request_queryset(), pk=request_id, customer=request.user)


def get_my_item(request, item_id):
    return get_object_or_404(
        EventRequestItem.objects.select_related("request"), pk=item_id, request__customer=request.user
    )


def detail_response(request, event_request_id, status_code=status.HTTP_200_OK):
    """Re-read the request so the answer always shows fresh data."""
    event_request = get_my_request(request, event_request_id)
    return Response(RequestDetailSerializer(event_request, context={"request": request}).data, status=status_code)


class MyRequestSearchAPIView(APIView):
    """#C  POST /api/v1/customer/requests/search/  {"status"?, "state_id"?, "city_id"?, "page", "page_size"}"""

    permission_classes = [IsCustomer]

    def post(self, request):
        serializer = CustomerRequestSearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data

        services.close_past_requests(customer=request.user)  # past event dates close on read
        requests = request_queryset().filter(customer=request.user)
        if filters.get("status"):
            requests = requests.filter(status=filters["status"])
        requests = filter_by_location(requests, filters, "city")
        return page_response(requests, RequestCardSerializer, filters, request)


class MyRequestCreateAPIView(APIView):
    """#C  POST /api/v1/customer/requests/create/  {"event_type_id", "event_date", "city_id", "venue_type_id"?, "venue"?, "venue_address"?, "landmark"?, "venue_pincode"?, ...}  -> new DRAFT request. venue_pincode is required before submit."""

    permission_classes = [IsCustomer]

    def post(self, request):
        serializer = RequestInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        event_request = EventRequest.objects.create(customer=request.user, **serializer.validated_data)
        services.add_history(event_request, user=request.user, note="Request created.")
        return detail_response(request, event_request.pk, status.HTTP_201_CREATED)


class MyRequestDetailAPIView(APIView):
    """#C  POST /api/v1/customer/requests/detail/  {"id"}  -> items, estimated total, connected suppliers."""

    permission_classes = [IsCustomer]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return detail_response(request, serializer.validated_data["id"])


class MyRequestUpdateAPIView(APIView):
    """#C  POST /api/v1/customer/requests/update/  {"id", ...changed fields}  (DRAFT only)"""

    permission_classes = [IsCustomer]

    def post(self, request):
        id_serializer = IdInputSerializer(data=request.data)
        id_serializer.is_valid(raise_exception=True)
        event_request = get_my_request(request, id_serializer.validated_data["id"])
        services.require_draft(event_request)

        serializer = RequestInputSerializer(event_request, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        changes = serializer.validated_data
        for field, value in changes.items():
            setattr(event_request, field, value)
        if changes:
            event_request.save(update_fields=[*changes, "updated_at"])
        return detail_response(request, event_request.pk)


class MyRequestDeleteAPIView(APIView):
    """#C  POST /api/v1/customer/requests/delete/  {"id"}  (DRAFT only; submitted ones are cancelled instead)"""

    permission_classes = [IsCustomer]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        event_request = get_my_request(request, serializer.validated_data["id"])
        services.require_draft(event_request)
        event_request.delete()
        return Response({"message": "Request deleted."})


class MyItemAddAPIView(APIView):
    """
    #C  POST /api/v1/customer/requests/items/add/
        {"request_id", "category_id", "preferred_listing_id"?, "quantity"?, "notes"?}
    """

    permission_classes = [IsCustomer]

    def post(self, request):
        serializer = ItemAddInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        event_request = get_my_request(request, data["request_id"])
        services.require_draft(event_request)
        if event_request.items.count() >= 30:
            return Response(
                {"message": "A request can have at most 30 services.", "errors": {}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        listing_ids = data.get("preferred_listing_ids")
        if listing_ids is None and data.get("preferred_listing_id") is not None:
            listing_ids = [data["preferred_listing_id"]]

        item = EventRequestItem.objects.create(
            request=event_request,
            category_id=data["category_id"],
            quantity=data["quantity"],
            notes=data["notes"],
        )
        if listing_ids:
            try:
                services.set_item_preferences(item, listing_ids, customer=request.user)
            except Exception:
                item.delete()
                raise
        return detail_response(request, event_request.pk, status.HTTP_201_CREATED)


class MyItemUpdateAPIView(APIView):
    """#C  POST /api/v1/customer/requests/items/update/  {"id": <item id>, "quantity"?, "notes"?, "preferred_listing_id"?}"""

    permission_classes = [IsCustomer]

    def post(self, request):
        serializer = ItemUpdateInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        item = get_my_item(request, data["id"])
        if item.selection_status != EventRequestItem.SelectionStatus.EXHAUSTED:
            services.require_draft(item.request)

        if "preferred_listing_ids" in data:
            services.set_item_preferences(item, data["preferred_listing_ids"], customer=request.user)
        elif "preferred_listing_id" in data:
            if data["preferred_listing_id"] is None:
                item.preferred_listing = None
                item.supplier_preferences.all().delete()
            else:
                services.set_item_preferences(item, [data["preferred_listing_id"]], customer=request.user)
        if "quantity" in data:
            item.quantity = data["quantity"]
        if "notes" in data:
            item.notes = data["notes"]
        item.save()
        return detail_response(request, item.request_id)


class MyItemRemoveAPIView(APIView):
    """#C  POST /api/v1/customer/requests/items/remove/  {"id": <item id>}"""

    permission_classes = [IsCustomer]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        item = get_my_item(request, serializer.validated_data["id"])
        services.require_draft(item.request)
        request_id = item.request_id
        item.delete()
        return detail_response(request, request_id)


class MyRequestSubmitAPIView(APIView):
    """#C  POST /api/v1/customer/requests/submit/  {"id", "acknowledge_sequential": true}  DRAFT -> SUPPLIERS_CONTACTED"""

    permission_classes = [IsCustomer]

    def post(self, request):
        serializer = SubmitRequestInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        event_request = get_my_request(request, serializer.validated_data["id"])
        services.submit_request(
            event_request,
            request.user,
            acknowledge_sequential=serializer.validated_data["acknowledge_sequential"],
        )
        return detail_response(request, event_request.pk)


class MyLeadDecisionAPIView(APIView):
    """#C  POST /api/v1/customer/requests/lead-decision/  {"lead_id", "decision": "ACCEPT"|"REJECT", "reason"?}"""

    permission_classes = [IsCustomer]

    def post(self, request):
        serializer = CustomerLeadDecisionInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        lead = get_object_or_404(
            Lead.objects.select_related("request_item__request"),
            pk=data["lead_id"],
        )
        services.customer_decide_lead(
            lead,
            customer=request.user,
            decision=data["decision"],
            reason=data.get("reason", ""),
        )
        return detail_response(request, lead.request_item.request_id)


class MyRequestCancelAPIView(APIView):
    """#C  POST /api/v1/customer/requests/cancel/  {"id", "reason"}"""

    permission_classes = [IsCustomer]

    def post(self, request):
        serializer = ReasonInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        event_request = get_my_request(request, serializer.validated_data["id"])
        services.change_status(
            event_request, EventRequest.Status.CANCELLED, user=request.user,
            note=serializer.validated_data["reason"],
        )
        return detail_response(request, event_request.pk)


class MyRequestConfirmAPIView(APIView):
    """#C  POST /api/v1/customer/requests/confirm/  {"id"}  SUPPLIERS_CONTACTED -> CONFIRMED (after a connection)"""

    permission_classes = [IsCustomer]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        event_request = get_my_request(request, serializer.validated_data["id"])
        services.customer_confirm(event_request, request.user)
        return detail_response(request, event_request.pk)


class MyRequestTimelineAPIView(APIView):
    """#C  POST /api/v1/customer/requests/timeline/  {"id"}  -> status history, oldest first."""

    permission_classes = [IsCustomer]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        event_request = get_my_request(request, serializer.validated_data["id"])
        return Response(HistorySerializer(event_request.history.all(), many=True).data)


# ===========================================================================
# Admin: request inbox and work  (#A)
# ===========================================================================

def admin_detail_response(request, event_request_id, status_code=status.HTTP_200_OK):
    event_request = get_object_or_404(admin_request_queryset(), pk=event_request_id)
    return Response(AdminRequestDetailSerializer(event_request, context={"request": request}).data, status=status_code)


class AdminRequestSearchAPIView(APIView):
    """#A  POST /api/v1/admin/requests/search/  -> request inbox with filters + paging."""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = AdminRequestSearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data

        services.close_past_requests()  # past event dates close on read
        # Drafts belong to the customer until they are submitted.
        requests = (
            EventRequest.objects.exclude(status=EventRequest.Status.DRAFT)
            .select_related("event_type", "city__state", "customer", "assigned_to")
            .prefetch_related("items")
            .order_by("-submitted_at", "-id")
        )
        if filters.get("status"):
            requests = requests.filter(status=filters["status"])
        requests = filter_by_location(requests, filters, "city")
        if filters.get("event_type_id"):
            requests = requests.filter(event_type_id=filters["event_type_id"])
        if filters.get("date_from"):
            requests = requests.filter(event_date__gte=filters["date_from"])
        if filters.get("date_to"):
            requests = requests.filter(event_date__lte=filters["date_to"])
        if filters.get("assigned_to_id"):
            requests = requests.filter(assigned_to_id=filters["assigned_to_id"])
        if filters.get("unassigned"):
            requests = requests.filter(assigned_to__isnull=True)
        if filters.get("search"):
            text = filters["search"].strip().lstrip("#")
            query = Q(customer__email__icontains=text) | Q(customer__phone__icontains=text) | Q(
                customer__customer_profile__full_name__icontains=text
            )
            if text.isdigit():
                query |= Q(pk=int(text))
            requests = requests.filter(query)

        return page_response(requests, AdminRequestCardSerializer, filters, request)


class AdminRequestCountsAPIView(APIView):
    """#A  GET /api/v1/admin/requests/counts/  -> number of requests per status (dashboard)."""

    permission_classes = [IsAdmin]

    def get(self, request):
        services.close_past_requests()
        rows = EventRequest.objects.values("status").annotate(total=Count("id"))
        counts = {choice: 0 for choice in EventRequest.Status.values}
        for row in rows:
            counts[row["status"]] = row["total"]
        counts.pop(EventRequest.Status.DRAFT, None)
        return Response(counts)


class AdminRequestDetailAPIView(APIView):
    """#A  POST /api/v1/admin/requests/detail/  {"id"}  -> everything: customer, items, leads, notes, history."""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.close_past_requests()  # past event dates close on read
        return admin_detail_response(request, serializer.validated_data["id"])


class AdminRequestAssignAPIView(APIView):
    """#A  POST /api/v1/admin/requests/assign/  {"id", "admin_id"}  (admin_id null = unassign)"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = AssignInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        event_request = get_object_or_404(EventRequest, pk=data["id"])
        admin_user = None
        if data["admin_id"] is not None:
            admin_user = get_object_or_404(User, pk=data["admin_id"], role=User.Role.ADMIN, is_active=True)

        before = {"assigned_to_id": event_request.assigned_to_id}
        event_request.assigned_to = admin_user
        event_request.save(update_fields=["assigned_to", "updated_at"])
        log_action(
            request, action="request.assign", target=event_request,
            before=before, after={"assigned_to_id": event_request.assigned_to_id},
        )
        return admin_detail_response(request, event_request.pk)


class AdminRequestNoteAddAPIView(APIView):
    """#A  POST /api/v1/admin/requests/notes/add/  {"id", "text"}  (internal, customers never see it)"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = NoteInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        event_request = get_object_or_404(EventRequest, pk=serializer.validated_data["id"])
        RequestNote.objects.create(request=event_request, author=request.user, text=serializer.validated_data["text"])
        return admin_detail_response(request, event_request.pk, status.HTTP_201_CREATED)


class AdminRequestChangeStatusAPIView(APIView):
    """
    #A  POST /api/v1/admin/requests/change-status/  {"id", "status", "note"?}
    Allowed moves: SUBMITTED -> UNDER_REVIEW -> SUPPLIERS_CONTACTED -> CONFIRMED -> COMPLETED,
    and CANCELLED from any open status (note = reason).
    """

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = ChangeStatusInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        event_request = get_object_or_404(EventRequest, pk=data["id"])
        if event_request.status == EventRequest.Status.DRAFT:
            return Response(
                {"message": "The customer has not submitted this request yet.", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )
        if data["status"] == EventRequest.Status.CANCELLED and not data["note"]:
            return Response(
                {"message": "Give a reason (note) when cancelling.", "errors": {"note": ["Required when cancelling."]}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        before = {"status": event_request.status}
        services.change_status(event_request, data["status"], user=request.user, note=data["note"])
        log_action(
            request, action="request.status", target=event_request,
            before=before, after={"status": event_request.status}, reason=data["note"],
        )
        return admin_detail_response(request, event_request.pk)


class AdminRequestUpdateAPIView(APIView):
    """#A  POST /api/v1/admin/requests/update/  {"id", "event_date"?, "venue_type_id"?, "venue"?, "venue_address"?, "landmark"?, "venue_pincode"?, "guest_count"?, "note"}"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = AdminRequestUpdateInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)

        event_request = get_object_or_404(EventRequest, pk=data.pop("id"))
        note = data.pop("note")
        if event_request.status in (EventRequest.Status.COMPLETED, EventRequest.Status.CANCELLED):
            return Response(
                {"message": f"A {event_request.status} request cannot be changed.", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )

        if "venue_pincode" in data:
            data["venue_pincode"] = check_pincode(data["venue_pincode"], event_request.city, field="venue_pincode")

        before = {field: str(getattr(event_request, field)) for field in data}
        for field, value in data.items():
            setattr(event_request, field, value)
        if data:
            event_request.save(update_fields=[*data, "updated_at"])
        services.add_history(event_request, user=request.user, note=note)
        log_action(
            request, action="request.update", target=event_request,
            before=before, after={field: str(value) for field, value in data.items()}, reason=note,
        )
        return admin_detail_response(request, event_request.pk)


class AdminSuggestSuppliersAPIView(APIView):
    """
    #A  POST /api/v1/admin/requests/suggest-suppliers/  {"item_id"}
    Live listings in the item's category that serve the request's city, cheapest first.
    """

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = ItemIdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        item = get_object_or_404(EventRequestItem.objects.select_related("request"), pk=serializer.validated_data["item_id"])

        sent_supplier_ids = set(item.leads.values_list("supplier_id", flat=True))
        context = {"request": request, "sent_supplier_ids": sent_supplier_ids, "budget": item.request.budget}
        return Response(SuggestionSerializer(services.suggest_listings(item), many=True, context=context).data)


class AdminSendLeadsAPIView(APIView):
    """
    #A  POST /api/v1/admin/requests/send-to-suppliers/  {"item_id", "listing_ids": [..], "message"?}
    One lead per supplier. Suppliers that already got this item are skipped.
    """

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = SendLeadsInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        item = get_object_or_404(EventRequestItem.objects.select_related("request"), pk=data["item_id"])
        created, skipped = services.send_leads(
            item, listing_ids=data["listing_ids"], admin_user=request.user, message=data["message"]
        )
        log_action(
            request, action="request.send_leads", target=item.request,
            after={"item_id": item.pk, "lead_ids": [lead.pk for lead in created], "skipped_listing_ids": skipped},
        )
        response = admin_detail_response(request, item.request_id, status.HTTP_201_CREATED)
        response.data["created_lead_ids"] = [lead.pk for lead in created]
        response.data["skipped_listing_ids"] = skipped
        return response


class AdminConnectAPIView(APIView):
    """
    #A  POST /api/v1/admin/requests/connect/  {"lead_id", "agreed_price"?, "platform_fee"?}
    Lead must be ACCEPTED or QUOTED. After this, customer and supplier see each other's contact.
    """

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = ConnectInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        lead = get_object_or_404(
            Lead.objects.select_related("supplier", "request_item__request", "request_item__category"),
            pk=data["lead_id"],
        )
        connection = services.connect(
            lead, admin_user=request.user,
            agreed_price=data.get("agreed_price"), platform_fee=data.get("platform_fee"),
        )
        log_action(
            request, action="request.connect", target=connection.request,
            after={"connection_id": connection.pk, "lead_id": lead.pk, "supplier_id": lead.supplier_id},
        )
        return admin_detail_response(request, connection.request_id, status.HTTP_201_CREATED)


# ===========================================================================
# Supplier: leads  (#S)
# ===========================================================================

def get_my_lead(request, lead_id):
    return get_object_or_404(lead_queryset(), pk=lead_id, supplier__user=request.user)


def lead_response(request, lead_id):
    lead = get_my_lead(request, lead_id)
    return Response(SupplierLeadDetailSerializer(lead, context={"request": request}).data)


class SupplierDashboardAPIView(APIView):
    """
    #S  GET /api/v1/supplier/dashboard/
    -> profile, subscription, cards (leads, answer rate, jobs, rating ...), upcoming events,
       6-month trend graph, numbers per listing
    """

    permission_classes = [IsSupplier]

    def get(self, request):
        from accounts.models import SupplierProfile

        supplier = get_object_or_404(SupplierProfile, user=request.user)
        return Response(services.supplier_dashboard(supplier))


class MyLeadSearchAPIView(APIView):
    """#S  POST /api/v1/supplier/leads/search/  {"status"?, "state_id"?, "city_id"?, "page", "page_size"}"""

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = SupplierLeadSearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data

        services.expire_old_leads(supplier_user=request.user)  # statuses up to date on read
        leads = lead_queryset().filter(supplier__user=request.user)
        if filters.get("status"):
            leads = leads.filter(status=filters["status"])
        leads = filter_by_location(leads, filters, "request_item__request__city")
        return page_response(leads, SupplierLeadCardSerializer, filters, request)


class MyLeadDetailAPIView(APIView):
    """#S  POST /api/v1/supplier/leads/detail/  {"id"}  -> marks SENT as VIEWED. Customer contact only after connect."""

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        lead = get_my_lead(request, serializer.validated_data["id"])
        services.mark_viewed(lead)
        return lead_response(request, lead.pk)


class MyLeadAcceptAPIView(APIView):
    """#S  POST /api/v1/supplier/leads/accept/  {"id", "message"?}"""

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = AcceptInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        lead = get_my_lead(request, serializer.validated_data["id"])
        services.answer_lead(lead, new_status=Lead.Status.ACCEPTED, message=serializer.validated_data["message"])
        return lead_response(request, lead.pk)


class MyLeadDeclineAPIView(APIView):
    """#S  POST /api/v1/supplier/leads/decline/  {"id", "reason"}"""

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = ReasonInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        lead = get_my_lead(request, serializer.validated_data["id"])
        services.answer_lead(lead, new_status=Lead.Status.DECLINED, decline_reason=serializer.validated_data["reason"])
        return lead_response(request, lead.pk)


class MyLeadQuoteAPIView(APIView):
    """#S  POST /api/v1/supplier/leads/quote/  {"id", "quoted_price", "message"?}"""

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = QuoteInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        lead = get_my_lead(request, data["id"])
        services.answer_lead(
            lead, new_status=Lead.Status.QUOTED, message=data["message"], quoted_price=data["quoted_price"]
        )
        return lead_response(request, lead.pk)


class MyLeadMarkDoneAPIView(APIView):
    """#S  POST /api/v1/supplier/leads/mark-done/  {"id"}  -> after the event (request CONFIRMED)."""

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        lead = get_my_lead(request, serializer.validated_data["id"])
        connection = Connection.objects.select_related("request").filter(lead=lead).first()
        if connection is None:
            return Response(
                {"message": "You are not connected with this customer yet.", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )
        services.mark_job_done(connection)
        return lead_response(request, lead.pk)




class MyRequestFeeCreateOrderAPIView(APIView):
    """#C  POST /api/v1/customer/requests/fee/create-order/  {"id"} -> Razorpay order for ₹100 repeat order fee."""

    permission_classes = [IsCustomer]

    def post(self, request):
        from django.conf import settings
        from payments import razorpay

        request_id = request.data.get("id")
        if not request_id:
            return Response({"message": "id is required."}, status=status.HTTP_400_BAD_REQUEST)
        event_request = get_my_request(request, request_id)
        if event_request.is_fee_paid:
            return Response({"message": "Fee already paid.", "is_fee_paid": True})

        order = razorpay.create_order(
            amount_paise=10000,
            currency="INR",
            receipt=f"req_fee_{event_request.pk}",
            notes={"request_id": str(event_request.pk), "customer_id": str(request.user.pk)},
        )
        return Response(
            {
                "order_id": order["id"],
                "amount": 10000,
                "currency": "INR",
                "key_id": settings.RAZORPAY_KEY_ID,
            }
        )


class MyRequestFeeVerifyAPIView(APIView):
    """#C  POST /api/v1/customer/requests/fee/verify/  {"id", "razorpay_order_id", "razorpay_payment_id", "razorpay_signature"}"""

    permission_classes = [IsCustomer]

    def post(self, request):
        from decimal import Decimal
        from payments import razorpay

        request_id = request.data.get("id")
        order_id = request.data.get("razorpay_order_id", "")
        payment_id = request.data.get("razorpay_payment_id", "")
        signature = request.data.get("razorpay_signature", "")

        if not all([request_id, order_id, payment_id, signature]):
            return Response(
                {"message": "id, razorpay_order_id, razorpay_payment_id, and razorpay_signature are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        event_request = get_my_request(request, request_id)
        if not razorpay.check_payment_signature(order_id, payment_id, signature):
            return Response({"message": "Invalid payment signature."}, status=status.HTTP_400_BAD_REQUEST)

        event_request.submission_fee = Decimal("100.00")
        event_request.is_fee_paid = True
        event_request.save(update_fields=["submission_fee", "is_fee_paid", "updated_at"])
        return Response({"message": "Fee paid successfully.", "is_fee_paid": True})
