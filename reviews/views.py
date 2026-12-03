"""
Review APIs.

#A = admin   #S = supplier   #C = customer   (browse = public, works before login)
Ids are never in the URL; they go in the JSON body.
"""
import math

from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import SupplierProfile
from adminpanel.reports import in_date_range
from adminpanel.services import log_action
from common.permissions import IsAdmin, IsCustomer, IsSupplier
from listings.services import visible_listings

from . import services
from .models import Review
from .serializers import (
    AdminReviewSearchInputSerializer,
    AdminReviewSerializer,
    HideInputSerializer,
    MyReviewSerializer,
    PageInputSerializer,
    PublicReviewSearchInputSerializer,
    ReplyInputSerializer,
    ReviewCreateInputSerializer,
    ReviewSerializer,
    SupplierReviewSearchInputSerializer,
    SupplierReviewSerializer,
    ToReviewSerializer,
)


def review_queryset():
    return Review.objects.select_related(
        "customer", "supplier", "listing", "request__event_type", "connection__request_item__category"
    )


def page_data(queryset, serializer_class, filters, request):
    page, page_size = filters["page"], filters["page_size"]
    total = queryset.count()
    start = (page - 1) * page_size
    return {
        "count": total,
        "page": page,
        "page_size": page_size,
        "total_pages": math.ceil(total / page_size),
        "results": serializer_class(queryset[start:start + page_size], many=True, context={"request": request}).data,
    }


# ===========================================================================
# Customer  (#C)
# ===========================================================================

class MyReviewCreateAPIView(APIView):
    """
    #C  POST /api/v1/customer/reviews/create/
        {"connection_id", "rating": 1-5, "comment", "delivered": true|false}
    delivered=false needs a comment and opens a support ticket for our team.
    """

    permission_classes = [IsCustomer]

    def post(self, request):
        serializer = ReviewCreateInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        review = services.create_review(request.user, **serializer.validated_data)
        review = review_queryset().get(pk=review.pk)
        data = MyReviewSerializer(review, context={"request": request}).data
        data["ticket_id"] = review.tickets.values_list("pk", flat=True).first()
        return Response(data, status=status.HTTP_201_CREATED)


class MyReviewSearchAPIView(APIView):
    """
    #C  POST /api/v1/customer/reviews/search/  {"page", "page_size"}
    -> {"to_review": [suppliers I can still rate], "count", ..., "results": [my reviews]}
    """

    permission_classes = [IsCustomer]

    def post(self, request):
        serializer = PageInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        to_review = services.connections_to_review(request.user)[:50]
        reviews = review_queryset().filter(customer=request.user)
        return Response({
            "to_review": ToReviewSerializer(to_review, many=True).data,
            **page_data(reviews, MyReviewSerializer, serializer.validated_data, request),
        })


# ===========================================================================
# Supplier  (#S)
# ===========================================================================

class SupplierReviewSearchAPIView(APIView):
    """
    #S  POST /api/v1/supplier/reviews/search/  {"rating"?, "page", "page_size"}
    -> {"summary": {"average", "count", "stars"}, "count", ..., "results"}
    Hidden reviews are listed (is_hidden) but do not count in the rating.
    """

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = SupplierReviewSearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data
        supplier = get_object_or_404(SupplierProfile, user=request.user)

        reviews = review_queryset().filter(supplier=supplier)
        if filters.get("rating"):
            reviews = reviews.filter(rating=filters["rating"])
        return Response({
            "summary": services.rating_summary(services.visible_reviews().filter(supplier=supplier)),
            **page_data(reviews, SupplierReviewSerializer, filters, request),
        })


class SupplierReviewReplyAPIView(APIView):
    """#S  POST /api/v1/supplier/reviews/reply/  {"id", "reply"}  (sending again replaces the reply)"""

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = ReplyInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        review = get_object_or_404(review_queryset(), pk=data["id"], supplier__user=request.user)
        services.reply(review, data["reply"])
        return Response(SupplierReviewSerializer(review, context={"request": request}).data)


# ===========================================================================
# Admin  (#A)
# ===========================================================================

class AdminReviewSearchAPIView(APIView):
    """
    #A  POST /api/v1/admin/reviews/search/
        {"supplier_id", "customer_id", "rating", "max_rating", "delivered", "is_hidden",
         "date_from", "date_to", "page", "page_size"}  (all optional)
    """

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = AdminReviewSearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data

        reviews = review_queryset().prefetch_related("tickets")
        for field in ("supplier_id", "customer_id", "rating"):
            if filters.get(field):
                reviews = reviews.filter(**{field: filters[field]})
        if filters.get("max_rating"):
            reviews = reviews.filter(rating__lte=filters["max_rating"])
        for field in ("delivered", "is_hidden"):
            if filters[field] is not None:
                reviews = reviews.filter(**{field: filters[field]})
        reviews = in_date_range(reviews, "created_at", filters.get("date_from"), filters.get("date_to"))
        return Response(page_data(reviews, AdminReviewSerializer, filters, request))


class AdminReviewHideAPIView(APIView):
    """#A  POST /api/v1/admin/reviews/hide/  {"id", "hidden": true|false, "reason" (needed to hide)}"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = HideInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        review = get_object_or_404(review_queryset().prefetch_related("tickets"), pk=data["id"])
        before = {"is_hidden": review.is_hidden}
        services.set_hidden(review, hidden=data["hidden"], reason=data["reason"], admin_user=request.user)
        log_action(
            request, action="review.hide" if data["hidden"] else "review.unhide", target=review,
            before=before, after={"is_hidden": review.is_hidden}, reason=data["reason"],
        )
        return Response(AdminReviewSerializer(review, context={"request": request}).data)


# ===========================================================================
# Public  (#C, works before login too)
# ===========================================================================

class BrowseReviewSearchAPIView(APIView):
    """
    #C  POST /api/v1/browse/reviews/search/  {"listing_id" or "supplier_id", "page", "page_size"}
    -> {"summary": {"average", "count", "stars"}, "count", ..., "results"}
    Reviews belong to the supplier, so a listing shows its supplier's reviews.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = PublicReviewSearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data

        if filters.get("listing_id"):
            listing = get_object_or_404(visible_listings(), pk=filters["listing_id"])
            supplier_id = listing.supplier_id
        else:
            supplier_id = filters["supplier_id"]
            if not visible_listings().filter(supplier_id=supplier_id).exists():
                raise Http404  # only suppliers with a live listing are public

        reviews = review_queryset().filter(supplier_id=supplier_id, is_hidden=False)
        return Response({
            "summary": services.rating_summary(services.visible_reviews().filter(supplier_id=supplier_id)),
            **page_data(reviews, ReviewSerializer, filters, request),
        })
