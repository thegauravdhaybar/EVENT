"""
Payment APIs (Razorpay).

#A = admin   #S = supplier   (+ the Razorpay webhook, called by Razorpay itself)
Ids are never in the URL; they go in the JSON body.

App flow:
  1. POST supplier/payments/create-order/ {"plan_id"}  -> Razorpay order + key id
  2. App opens Razorpay checkout with those values, the supplier pays.
  3. POST supplier/payments/verify/ with the 3 values checkout returns -> plan active.
  Razorpay also calls the webhook; whichever arrives first activates the plan,
  the other one changes nothing.
"""
import json
import logging
import math

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import SupplierProfile
from adminpanel.reports import in_date_range
from common.permissions import IsAdmin, IsSupplier
from subscriptions.models import SubscriptionPlan

from . import razorpay, services
from .models import PaymentOrder, WebhookEvent
from .serializers import (
    AdminPaymentSearchInputSerializer,
    AdminPaymentSerializer,
    CreateOrderInputSerializer,
    IdInputSerializer,
    PaymentSearchInputSerializer,
    PaymentSerializer,
    VerifyInputSerializer,
)

logger = logging.getLogger(__name__)


def page_response(queryset, serializer_class, filters):
    page, page_size = filters["page"], filters["page_size"]
    total = queryset.count()
    start = (page - 1) * page_size
    return Response({
        "count": total,
        "page": page,
        "page_size": page_size,
        "total_pages": math.ceil(total / page_size),
        "results": serializer_class(queryset[start:start + page_size], many=True).data,
    })


# ===========================================================================
# Supplier  (#S)
# ===========================================================================

class CreateOrderAPIView(APIView):
    """#S  POST /api/v1/supplier/payments/create-order/  {"plan_id"}"""

    permission_classes = [IsSupplier]
    throttle_scope = "payments"

    def post(self, request):
        serializer = CreateOrderInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        supplier = get_object_or_404(SupplierProfile.objects.select_related("user"), user=request.user)
        if supplier.approval_status != SupplierProfile.ApprovalStatus.APPROVED:
            return Response(
                {"message": "Your account must be approved before buying a plan.", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )
        plan = get_object_or_404(SubscriptionPlan, pk=serializer.validated_data["plan_id"], is_active=True)
        if plan.price < 1:
            return Response(
                {"message": "This plan cannot be bought online. Please contact support.", "errors": {}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        order = services.create_order(supplier=supplier, plan=plan)
        return Response({
            "payment": PaymentSerializer(order).data,
            # Everything Razorpay checkout needs:
            "checkout": {
                "key": settings.RAZORPAY_KEY_ID,
                "order_id": order.razorpay_order_id,
                "amount": order.amount_paise,
                "currency": order.currency,
                "name": settings.INVOICE_COMPANY_NAME,
                "description": f"{order.plan_name} plan ({order.duration_months} month(s))",
                "prefill": {
                    "name": supplier.owner_name or supplier.business_name,
                    "email": request.user.email,
                    "contact": request.user.phone,
                },
            },
        }, status=status.HTTP_201_CREATED)


class VerifyPaymentAPIView(APIView):
    """
    #S  POST /api/v1/supplier/payments/verify/
        {"razorpay_order_id", "razorpay_payment_id", "razorpay_signature"}
    """

    permission_classes = [IsSupplier]
    throttle_scope = "payments"

    def post(self, request):
        serializer = VerifyInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        order = get_object_or_404(
            PaymentOrder, razorpay_order_id=data["razorpay_order_id"], supplier__user=request.user
        )
        if not razorpay.check_payment_signature(
            data["razorpay_order_id"], data["razorpay_payment_id"], data["razorpay_signature"]
        ):
            logger.warning("Bad payment signature for order %s", order.razorpay_order_id)
            return Response(
                {"message": "Payment could not be verified. If money was taken it will be "
                            "confirmed automatically in a few minutes.", "errors": {}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            order, _ = services.mark_paid(
                razorpay_order_id=order.razorpay_order_id,
                razorpay_payment_id=data["razorpay_payment_id"],
                signature=data["razorpay_signature"],
                confirmed_by=PaymentOrder.ConfirmedBy.VERIFY,
            )
        except IntegrityError:
            return Response(
                {"message": "This payment id was already used for another order.", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(PaymentSerializer(order).data)


class MyPaymentSearchAPIView(APIView):
    """#S  POST /api/v1/supplier/payments/search/  {"status"?, "page", "page_size"}"""

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = PaymentSearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data

        services.expire_old_orders()  # statuses up to date on read (no worker needed)
        payments = PaymentOrder.objects.filter(supplier__user=request.user)
        if filters.get("status"):
            payments = payments.filter(status=filters["status"])
        return page_response(payments, PaymentSerializer, filters)


class MyInvoiceAPIView(APIView):
    """#S  POST /api/v1/supplier/payments/invoice/  {"id"}  (PAID payments only)"""

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = get_object_or_404(
            PaymentOrder.objects.select_related("supplier__user", "subscription"),
            pk=serializer.validated_data["id"], supplier__user=request.user, status=PaymentOrder.Status.PAID,
        )
        return Response(services.invoice_data(order))


# ===========================================================================
# Admin  (#A)
# ===========================================================================

class AdminPaymentSearchAPIView(APIView):
    """
    #A  POST /api/v1/admin/payments/search/
        {"status", "supplier_id", "plan_id", "date_from", "date_to",
         "search" (invoice no / Razorpay id / business name / email), "page", "page_size"}
    """

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = AdminPaymentSearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data

        services.expire_old_orders()  # statuses up to date on read (no worker needed)
        payments = PaymentOrder.objects.select_related("supplier__user")
        if filters.get("status"):
            payments = payments.filter(status=filters["status"])
        if filters.get("supplier_id"):
            payments = payments.filter(supplier_id=filters["supplier_id"])
        if filters.get("plan_id"):
            payments = payments.filter(plan_id=filters["plan_id"])
        payments = in_date_range(payments, "created_at", filters.get("date_from"), filters.get("date_to"))
        if filters.get("search"):
            text = filters["search"].strip()
            payments = payments.filter(
                Q(invoice_number__icontains=text)
                | Q(razorpay_order_id__icontains=text)
                | Q(razorpay_payment_id__icontains=text)
                | Q(supplier__business_name__icontains=text)
                | Q(supplier__user__email__icontains=text)
            )
        return page_response(payments, AdminPaymentSerializer, filters)


class AdminPaymentDetailAPIView(APIView):
    """#A  POST /api/v1/admin/payments/detail/  {"id"}  -> payment + invoice (when paid)"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = get_object_or_404(
            PaymentOrder.objects.select_related("supplier__user", "subscription"), pk=serializer.validated_data["id"]
        )
        data = AdminPaymentSerializer(order).data
        data["invoice"] = services.invoice_data(order) if order.status == PaymentOrder.Status.PAID else None
        return Response(data)


# ===========================================================================
# Razorpay webhook (no login: checked with the webhook secret)
# ===========================================================================

class RazorpayWebhookAPIView(APIView):
    """
    POST /api/v1/payments/razorpay/webhook/   (set this URL in the Razorpay dashboard)
    Events used: payment.captured, order.paid, payment.failed.
    Answers 200 for anything with a valid signature so Razorpay stops resending.
    """

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    def post(self, request):
        raw_body = request.body  # must be the exact bytes Razorpay signed
        if not razorpay.check_webhook_signature(raw_body, request.headers.get("X-Razorpay-Signature", "")):
            logger.warning("Razorpay webhook with a bad signature")
            return Response({"message": "Invalid signature.", "errors": {}}, status=status.HTTP_400_BAD_REQUEST)

        try:
            body = json.loads(raw_body)
        except ValueError:
            return Response({"message": "Invalid JSON.", "errors": {}}, status=status.HTTP_400_BAD_REQUEST)

        event = body.get("event", "")
        event_id = request.headers.get("X-Razorpay-Event-Id") or f"{event}:{body.get('created_at', '')}"
        event_id = event_id[:64]
        try:
            # One transaction: if handling fails, the event is not saved and Razorpay's retry is processed.
            with transaction.atomic():
                record = WebhookEvent.objects.create(event_id=event_id, event=event[:64], payload=body)
                record.result = handle_webhook_event(event, body.get("payload", {}))
                record.save(update_fields=["result"])
        except IntegrityError:
            if WebhookEvent.objects.filter(event_id=event_id).exists():
                return Response({"status": "duplicate"})  # this event was already handled
            raise
        return Response({"status": "ok", "result": record.result})


def handle_webhook_event(event, payload):
    payment = payload.get("payment", {}).get("entity", {})
    order = payload.get("order", {}).get("entity", {})

    if event in ("payment.captured", "order.paid"):
        order_id = payment.get("order_id") or order.get("id")
        payment_id = payment.get("id")
        if not order_id or not payment_id:
            return "missing ids"
        paid_order, activated = services.mark_paid(
            razorpay_order_id=order_id,
            razorpay_payment_id=payment_id,
            confirmed_by=PaymentOrder.ConfirmedBy.WEBHOOK,
            amount_paise=payment.get("amount"),
        )
        if paid_order is None:
            return "unknown order"
        return "activated" if activated else "already paid"

    if event == "payment.failed":
        reason = payment.get("error_description") or "Payment failed"
        changed = services.mark_failed(razorpay_order_id=payment.get("order_id", ""), reason=reason)
        return "marked failed" if changed else "ignored"

    return "ignored event"
