"""
Subscription APIs.

#A = admin   #S = supplier   #C = customer (none here)
Ids are never in the URL; they go in the JSON body.
"""
import math
from datetime import timedelta

from django.db.models import ProtectedError, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from accounts.models import SupplierProfile
from adminpanel.services import log_action
from notifications.services import notify
from common.permissions import IsAdmin, IsSupplier

from . import services
from .models import SubscriptionPlan, SupplierSubscription
from .serializers import (
    AdminPlanSerializer,
    AdminSubscriptionSearchInputSerializer,
    AdminSubscriptionSerializer,
    CancelInputSerializer,
    ExtendInputSerializer,
    IdInputSerializer,
    ManualActivateInputSerializer,
    PlanInputSerializer,
    PlanSerializer,
    SubscriptionSerializer,
)


# ===========================================================================
# Public
# ===========================================================================
class PublicSubscriptionPlanListAPIView(APIView):
    """Public advertising website plan listing."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        plans = SubscriptionPlan.objects.filter(
            is_active=True
        ).order_by("sort_order", "price")

        return Response(PlanSerializer(plans, many=True).data)


# ===========================================================================
# Supplier  (#S)
# ===========================================================================

class PlanListAPIView(APIView):
    """#S  GET /api/v1/subscriptions/plans/  -> plans a supplier can buy."""

    permission_classes = [IsSupplier]

    def get(self, request):
        plans = SubscriptionPlan.objects.filter(is_active=True)
        return Response(PlanSerializer(plans, many=True).data)


class MySubscriptionAPIView(APIView):
    """#S  GET /api/v1/supplier/subscription/  -> current plan, days left, listings used."""

    permission_classes = [IsSupplier]

    def get(self, request):
        from listings.services import count_active_listings

        supplier = get_object_or_404(SupplierProfile, user=request.user)
        # Status is brought up to date on read, so it is right even if no job ran.
        services.expire_finished_subscriptions(supplier=supplier)
        services.send_renewal_reminders(supplier=supplier)
        current = services.get_current_subscription(supplier)
        upcoming = services.get_upcoming_subscriptions(supplier)

        return Response({
            "has_active_plan": current is not None,
            "current": SubscriptionSerializer(current).data if current else None,
            "days_left": services.days_left(current),
            "listings_used": max(count_active_listings(supplier), len(supplier.business_details or [])),
            "listings_limit": current.max_active_listings if current else 0,
            "upcoming": SubscriptionSerializer(upcoming, many=True).data,
        })


class MySubscriptionHistoryAPIView(APIView):
    """#S  GET /api/v1/supplier/subscription/history/  -> every plan I had."""

    permission_classes = [IsSupplier]

    def get(self, request):
        supplier = get_object_or_404(SupplierProfile, user=request.user)
        services.expire_finished_subscriptions(supplier=supplier)
        subscriptions = supplier.subscriptions.select_related("plan")
        return Response(SubscriptionSerializer(subscriptions, many=True).data)


# ===========================================================================
# Admin: plans  (#A)
# ===========================================================================

class AdminPlanListAPIView(APIView):
    """#A  GET /api/v1/admin/subscriptions/plans/  -> all plans (active and inactive)."""

    permission_classes = [IsAdmin]

    def get(self, request):
        return Response(AdminPlanSerializer(SubscriptionPlan.objects.all(), many=True).data)


class AdminPlanCreateAPIView(APIView):
    """#A  POST /api/v1/admin/subscriptions/plans/create/"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = PlanInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if SubscriptionPlan.objects.filter(name__iexact=data["name"]).exists():
            raise serializers.ValidationError({"name": ["A plan with this name already exists."]})

        plan = SubscriptionPlan.objects.create(**data)
        output = AdminPlanSerializer(plan).data
        log_action(request, action="plan.create", target=plan, after=dict(output))
        return Response(output, status=status.HTTP_201_CREATED)


class AdminPlanDetailAPIView(APIView):
    """#A  POST /api/v1/admin/subscriptions/plans/detail/  {"id"}"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        plan = get_object_or_404(SubscriptionPlan, pk=serializer.validated_data["id"])
        return Response(AdminPlanSerializer(plan).data)


class AdminPlanUpdateAPIView(APIView):
    """
    #A  POST /api/v1/admin/subscriptions/plans/update/  {"id", ...fields to change}
    Changes apply to future purchases only. Running subscriptions keep their terms.
    """

    permission_classes = [IsAdmin]

    def post(self, request):
        id_serializer = IdInputSerializer(data=request.data)
        id_serializer.is_valid(raise_exception=True)
        plan = get_object_or_404(SubscriptionPlan, pk=id_serializer.validated_data["id"])

        serializer = PlanInputSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        changes = serializer.validated_data

        new_name = changes.get("name", plan.name)
        if SubscriptionPlan.objects.filter(name__iexact=new_name).exclude(pk=plan.pk).exists():
            raise serializers.ValidationError({"name": ["A plan with this name already exists."]})

        before = dict(AdminPlanSerializer(plan).data)
        for field, value in changes.items():
            setattr(plan, field, value)
        if changes:
            plan.save(update_fields=[*changes, "updated_at"])

        after = dict(AdminPlanSerializer(plan).data)
        log_action(request, action="plan.update", target=plan, before=before, after=after)
        return Response(after)


class AdminPlanDeleteAPIView(APIView):
    """#A  POST /api/v1/admin/subscriptions/plans/delete/  {"id"}  (409 if anyone bought it)"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        plan = get_object_or_404(SubscriptionPlan, pk=serializer.validated_data["id"])
        plan_id = plan.pk
        before = dict(AdminPlanSerializer(plan).data)

        try:
            plan.delete()
        except ProtectedError:
            return Response(
                {"message": "This plan has been bought. Set is_active to false instead.", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )
        plan.pk = plan_id
        log_action(request, action="plan.delete", target=plan, before=before)
        return Response({"message": "Deleted."})


# ===========================================================================
# Admin: supplier subscriptions  (#A)
# ===========================================================================

class AdminSubscriptionSearchAPIView(APIView):
    """#A  POST /api/v1/admin/subscriptions/search/  -> filters + paging."""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = AdminSubscriptionSearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data
        services.expire_finished_subscriptions()  # statuses up to date on read (no worker needed)

        subscriptions = SupplierSubscription.objects.select_related(
            "plan", "supplier__user", "created_by"
        ).order_by("-created_at")
        if filters.get("status"):
            subscriptions = subscriptions.filter(status=filters["status"])
        if filters.get("supplier_id"):
            subscriptions = subscriptions.filter(supplier_id=filters["supplier_id"])
        if filters.get("plan_id"):
            subscriptions = subscriptions.filter(plan_id=filters["plan_id"])
        if filters.get("expiring_within_days") is not None:
            now = timezone.now()
            subscriptions = subscriptions.filter(
                status=SupplierSubscription.Status.ACTIVE,
                expires_at__gt=now,
                expires_at__lte=now + timedelta(days=filters["expiring_within_days"]),
            )
        if filters.get("search"):
            text = filters["search"]
            subscriptions = subscriptions.filter(
                Q(supplier__business_name__icontains=text) | Q(supplier__user__email__icontains=text)
            )

        page, page_size = filters["page"], filters["page_size"]
        total = subscriptions.count()
        start = (page - 1) * page_size
        return Response({
            "count": total,
            "page": page,
            "page_size": page_size,
            "total_pages": math.ceil(total / page_size),
            "results": AdminSubscriptionSerializer(subscriptions[start:start + page_size], many=True).data,
        })


class AdminSubscriptionActivateAPIView(APIView):
    """
    #A  POST /api/v1/admin/subscriptions/activate/
        {"supplier_id": 3, "plan_id": 1, "note": "Paid cash, receipt 552"}
    For offline payments. If a plan is running, the new one starts after it.
    """

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = ManualActivateInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        supplier = get_object_or_404(SupplierProfile, pk=data["supplier_id"])
        plan = get_object_or_404(SubscriptionPlan, pk=data["plan_id"], is_active=True)
        if supplier.approval_status != SupplierProfile.ApprovalStatus.APPROVED:
            return Response(
                {"message": "Approve the supplier before adding a plan.", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )

        subscription = services.activate_subscription(
            supplier=supplier,
            plan=plan,
            source=SupplierSubscription.Source.MANUAL,
            created_by=request.user,
            note=data["note"],
        )
        output = AdminSubscriptionSerializer(subscription).data
        log_action(
            request, action="subscription.activate", target=subscription,
            after=dict(output), reason=data["note"],
        )
        notify(
            supplier.user, kind="subscription.activated", title="Plan activated",
            body=f"Your {plan.name} plan is active until {timezone.localtime(subscription.expires_at):%d %b %Y}.",
            data={"subscription_id": subscription.pk},
        )
        return Response(output, status=status.HTTP_201_CREATED)


class AdminSubscriptionExtendAPIView(APIView):
    """#A  POST /api/v1/admin/subscriptions/extend/  {"id", "days", "reason"}"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = ExtendInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        subscription = get_object_or_404(SupplierSubscription, pk=data["id"])
        if subscription.status not in (SupplierSubscription.Status.ACTIVE, SupplierSubscription.Status.EXPIRED):
            return Response(
                {"message": f"Cannot extend a {subscription.status} subscription.", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )

        before = {"expires_at": subscription.expires_at.isoformat(), "status": subscription.status}
        services.extend_subscription(subscription, data["days"])
        if subscription.expires_at > timezone.now():
            subscription.status = SupplierSubscription.Status.ACTIVE
            subscription.save(update_fields=["status", "updated_at"])
        after = {"expires_at": subscription.expires_at.isoformat(), "status": subscription.status}

        log_action(
            request, action="subscription.extend", target=subscription,
            before=before, after=after, reason=data["reason"],
        )
        return Response(AdminSubscriptionSerializer(subscription).data)


class AdminSubscriptionCancelAPIView(APIView):
    """#A  POST /api/v1/admin/subscriptions/cancel/  {"id", "reason"}  -> listings hide at once."""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = CancelInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        subscription = get_object_or_404(SupplierSubscription, pk=data["id"])
        if subscription.status == SupplierSubscription.Status.CANCELLED:
            return Response(
                {"message": "Subscription is already cancelled.", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )

        before = {"status": subscription.status}
        services.cancel_subscription(subscription, data["reason"])
        log_action(
            request, action="subscription.cancel", target=subscription,
            before=before, after={"status": subscription.status}, reason=data["reason"],
        )
        return Response(AdminSubscriptionSerializer(subscription).data)

