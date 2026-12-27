"""
Listing APIs.

#A = admin   #S = supplier   #C = customer
Ids are never in the URL; they go in the JSON body (or form field for uploads).
"""
import math

from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import SupplierProfile
from adminpanel.services import log_action
from notifications.services import notify
from common.permissions import IsAdmin, IsSupplier
from events.models import Category
from locations.services import filter_by_location

from reviews.services import with_supplier_rating

from . import services
from .models import Listing, ListingMedia
from .serializers import (
    AdminListingCardSerializer,
    AdminListingDetailSerializer,
    AdminListingSearchInputSerializer,
    BrowseDetailInputSerializer,
    BrowseLocationInputSerializer,
    BrowseSearchInputSerializer,
    IdInputSerializer,
    ListingCardSerializer,
    ListingDetailSerializer,
    ListingInputSerializer,
    MediaReorderInputSerializer,
    MediaSerializer,
    MediaUploadInputSerializer,
    MySearchInputSerializer,
    OptionalReasonInputSerializer,
    PublicListingCardSerializer,
    PublicListingDetailSerializer,
    RequiredReasonInputSerializer,
)


def listing_queryset():
    """Listings with everything the serializers need, in few queries."""
    return Listing.objects.select_related("category", "supplier__user", "reviewed_by").prefetch_related(
        "media", "event_types", "cities"
    )


def get_my_listing(request, listing_id):
    """A listing of the logged in supplier. Other suppliers' listings give 404."""
    return get_object_or_404(listing_queryset(), pk=listing_id, supplier__user=request.user)


def get_my_media(request, media_id):
    return get_object_or_404(
        ListingMedia.objects.select_related("listing"), pk=media_id, listing__supplier__user=request.user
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


# ===========================================================================
# Supplier: my listings  (#S)
# ===========================================================================

class MyListingSearchAPIView(APIView):
    """#S  POST /api/v1/supplier/listings/search/  {"status"?, "page", "page_size"}"""

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = MySearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data

        listings = listing_queryset().filter(supplier__user=request.user)
        if filters.get("status"):
            listings = listings.filter(status=filters["status"])
        return page_response(listings, ListingCardSerializer, filters, request)


class MyListingCreateAPIView(APIView):
    """#S  POST /api/v1/supplier/listings/create/  -> new DRAFT listing."""

    permission_classes = [IsSupplier]

    def post(self, request):
        supplier = get_object_or_404(SupplierProfile, user=request.user)
        if supplier.approval_status == SupplierProfile.ApprovalStatus.BLOCKED:
            return Response(
                {"message": "Your account is blocked. Contact support.", "errors": {}},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = ListingInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        event_type_ids = data.pop("event_type_ids", [])
        city_ids = data.pop("city_ids", [])

        with transaction.atomic():
            listing = Listing.objects.create(supplier=supplier, **data)
            listing.event_types.set(event_type_ids)
            listing.cities.set(city_ids)

        listing = get_my_listing(request, listing.pk)
        return Response(
            ListingDetailSerializer(listing, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )


class MyListingDetailAPIView(APIView):
    """#S  POST /api/v1/supplier/listings/detail/  {"id"}"""

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        listing = get_my_listing(request, serializer.validated_data["id"])
        return Response(ListingDetailSerializer(listing, context={"request": request}).data)


class MyListingUpdateAPIView(APIView):
    """
    #S  POST /api/v1/supplier/listings/update/  {"id", ...only the fields that changed}
    Not allowed while PENDING_APPROVAL. An APPROVED or PAUSED listing goes back to DRAFT.
    """

    permission_classes = [IsSupplier]

    def post(self, request):
        id_serializer = IdInputSerializer(data=request.data)
        id_serializer.is_valid(raise_exception=True)
        listing = get_my_listing(request, id_serializer.validated_data["id"])

        if listing.status == Listing.Status.PENDING_APPROVAL:
            return Response(
                {"message": "This listing is waiting for admin review and cannot be edited now.", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )

        serializer = ListingInputSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        changes = dict(serializer.validated_data)
        event_type_ids = changes.pop("event_type_ids", None)
        city_ids = changes.pop("city_ids", None)

        with transaction.atomic():
            for field, value in changes.items():
                setattr(listing, field, value)
            if changes:
                listing.save(update_fields=[*changes, "updated_at"])
            if event_type_ids is not None:
                listing.event_types.set(event_type_ids)
            if city_ids is not None:
                listing.cities.set(city_ids)
            if changes or event_type_ids is not None or city_ids is not None:
                services.back_to_draft_if_live(listing)

        listing = get_my_listing(request, listing.pk)
        return Response(ListingDetailSerializer(listing, context={"request": request}).data)


class MyListingDeleteAPIView(APIView):
    """#S  POST /api/v1/supplier/listings/delete/  {"id"}  -> listing and its files are removed."""

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        listing = get_my_listing(request, serializer.validated_data["id"])
        services.delete_listing(listing)
        return Response({"message": "Listing deleted."})


class MyListingSubmitAPIView(APIView):
    """
    #S  POST /api/v1/supplier/listings/submit/  {"id"}
    DRAFT or REJECTED -> PENDING_APPROVAL. Needs: approved profile, running plan,
    a free place in the plan, at least one photo.
    """

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        listing = get_my_listing(request, serializer.validated_data["id"])
        services.submit_listing(listing)
        return Response(ListingDetailSerializer(listing, context={"request": request}).data)


class MyListingPauseAPIView(APIView):
    """#S  POST /api/v1/supplier/listings/pause/  {"id"}  APPROVED -> PAUSED (hidden, frees a plan place)"""

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        listing = get_my_listing(request, serializer.validated_data["id"])
        services.pause_listing(listing)
        return Response(ListingDetailSerializer(listing, context={"request": request}).data)


class MyListingResumeAPIView(APIView):
    """#S  POST /api/v1/supplier/listings/resume/  {"id"}  PAUSED -> APPROVED (checks plan again)"""

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        listing = get_my_listing(request, serializer.validated_data["id"])
        services.resume_listing(listing)
        return Response(ListingDetailSerializer(listing, context={"request": request}).data)


# ---- Supplier: photos and videos -------------------------------------------

class MyMediaUploadAPIView(APIView):
    """
    #S  POST /api/v1/supplier/listings/media/upload/
        multipart/form-data: listing_id, file, caption (optional)
        Photo: JPG, PNG, WEBP.  Video: MP4.  Type is read from the file itself.
    """

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = MediaUploadInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        listing = get_my_listing(request, data["listing_id"])
        if listing.status == Listing.Status.PENDING_APPROVAL:
            return Response(
                {"message": "This listing is waiting for admin review and cannot be edited now.", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )

        media = services.add_media(listing, uploaded_file=data["file"], caption=data["caption"])
        return Response(MediaSerializer(media, context={"request": request}).data, status=status.HTTP_201_CREATED)


class MyMediaDeleteAPIView(APIView):
    """#S  POST /api/v1/supplier/listings/media/delete/  {"id": <media id>}"""

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        media = get_my_media(request, serializer.validated_data["id"])
        if media.listing.status == Listing.Status.PENDING_APPROVAL:
            return Response(
                {"message": "This listing is waiting for admin review and cannot be edited now.", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )
        services.delete_media(media)
        return Response({"message": "Deleted."})


class MyMediaSetCoverAPIView(APIView):
    """#S  POST /api/v1/supplier/listings/media/set-cover/  {"id": <media id>}"""

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        media = get_my_media(request, serializer.validated_data["id"])
        services.set_cover(media)
        return Response(MediaSerializer(media, context={"request": request}).data)


class MyMediaReorderAPIView(APIView):
    """#S  POST /api/v1/supplier/listings/media/reorder/  {"listing_id", "media_ids": [5, 3, 4]}"""

    permission_classes = [IsSupplier]

    def post(self, request):
        serializer = MediaReorderInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        listing = get_my_listing(request, serializer.validated_data["listing_id"])
        services.reorder_media(listing, serializer.validated_data["media_ids"])
        media = ListingMedia.objects.filter(listing=listing)  # fresh query in the new order
        return Response(MediaSerializer(media, many=True, context={"request": request}).data)


# ===========================================================================
# Admin: listing approval  (#A)
# ===========================================================================

class AdminListingSearchAPIView(APIView):
    """#A  POST /api/v1/admin/listings/search/  -> approval queue and all listings."""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = AdminListingSearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data

        listings = listing_queryset()
        if filters.get("status"):
            listings = listings.filter(status=filters["status"])
            if filters["status"] == Listing.Status.PENDING_APPROVAL:
                listings = listings.order_by("submitted_at")  # oldest first in the queue
        if filters.get("supplier_id"):
            listings = listings.filter(supplier_id=filters["supplier_id"])
        if filters.get("category_id"):
            listings = listings.filter(category_id=filters["category_id"])
        if filters.get("is_package") is not None:
            listings = listings.filter(is_package=filters["is_package"])
        listings = filter_by_location(listings, filters, "cities")
        if filters.get("search"):
            text = filters["search"]
            listings = listings.filter(Q(title__icontains=text) | Q(supplier__business_name__icontains=text))

        return page_response(listings.distinct(), AdminListingCardSerializer, filters, request)


class AdminListingDetailAPIView(APIView):
    """#A  POST /api/v1/admin/listings/detail/  {"id"}"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = IdInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        listing = get_object_or_404(listing_queryset(), pk=serializer.validated_data["id"])
        return Response(AdminListingDetailSerializer(listing, context={"request": request}).data)


class AdminListingApproveAPIView(APIView):
    """#A  POST /api/v1/admin/listings/approve/  {"id", "reason"?}  PENDING_APPROVAL -> APPROVED"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = OptionalReasonInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        listing = get_object_or_404(listing_queryset(), pk=data["id"])
        if listing.status != Listing.Status.PENDING_APPROVAL:
            return Response(
                {"message": f"Only a PENDING_APPROVAL listing can be approved (now {listing.status}).", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )

        before, after = services.review_listing(listing, approve=True, admin_user=request.user, reason=data["reason"])
        log_action(request, action="listing.approve", target=listing, before=before, after=after, reason=data["reason"])
        notify(
            listing.supplier.user, kind="listing.approved", title="Listing approved",
            body=f'"{listing.title}" is now live for customers.', data={"listing_id": listing.pk},
        )
        return Response(AdminListingDetailSerializer(listing, context={"request": request}).data)


class AdminListingRejectAPIView(APIView):
    """
    #A  POST /api/v1/admin/listings/reject/  {"id", "reason"}
    From PENDING_APPROVAL, or from APPROVED / PAUSED to take a live listing down.
    """

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = RequiredReasonInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        listing = get_object_or_404(listing_queryset(), pk=data["id"])
        allowed = (Listing.Status.PENDING_APPROVAL, Listing.Status.APPROVED, Listing.Status.PAUSED)
        if listing.status not in allowed:
            return Response(
                {"message": f"A {listing.status} listing cannot be rejected.", "errors": {}},
                status=status.HTTP_409_CONFLICT,
            )

        before, after = services.review_listing(listing, approve=False, admin_user=request.user, reason=data["reason"])
        log_action(request, action="listing.reject", target=listing, before=before, after=after, reason=data["reason"])
        notify(
            listing.supplier.user, kind="listing.rejected", title="Listing needs changes",
            body=f'"{listing.title}" was not approved. Reason: {data["reason"]}', data={"listing_id": listing.pk},
        )
        return Response(AdminListingDetailSerializer(listing, context={"request": request}).data)


# ===========================================================================
# Customer browse  (#C, public: works before login too)
# ===========================================================================

class BrowseCategoryListAPIView(APIView):
    """
    #C  GET  /api/v1/browse/categories/  -> active categories with the number of visible listings.
    #C  POST /api/v1/browse/categories/  {"state_id"?, "city_id"?}  -> same, counting only listings
        that serve the chosen city (or any city of the chosen state).
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        return self.categories({})

    def post(self, request):
        serializer = BrowseLocationInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self.categories(serializer.validated_data)

    def categories(self, filters):
        visible_ids = filter_by_location(services.visible_listings(), filters, "cities").values("id")
        categories = Category.objects.filter(is_active=True).annotate(
            listing_count=Count("listings", filter=Q(listings__id__in=visible_ids))
        )
        return Response([
            {
                "id": category.id,
                "name": category.name,
                "icon": category.icon,
                "listing_count": category.listing_count,
            }
            for category in categories
        ])


class BrowseListingSearchAPIView(APIView):
    """
    #C  POST /api/v1/browse/listings/search/
        {"category_id", "state_id", "city_id", "event_type_id", "min_price", "max_price",
         "search", "sort": "newest|price_low|price_high", "page", "page_size"}  (all optional)
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = BrowseSearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data

        listings = services.visible_listings().select_related("category", "supplier__city").prefetch_related("media")
        if filters.get("category_id"):
            listings = listings.filter(category_id=filters["category_id"])
        if filters.get("is_package") is not None:
            listings = listings.filter(is_package=filters["is_package"])
        listings = filter_by_location(listings, filters, "cities")
        if filters.get("event_type_id"):
            listings = listings.filter(event_types__id=filters["event_type_id"])
        if filters.get("min_price") is not None:
            listings = listings.filter(price__gte=filters["min_price"])
        if filters.get("max_price") is not None:
            listings = listings.filter(price__lte=filters["max_price"])
        if filters.get("search"):
            text = filters["search"]
            listings = listings.filter(
                Q(title__icontains=text) | Q(description__icontains=text) | Q(supplier__business_name__icontains=text)
            )
        if filters.get("lat") is not None and filters.get("lng") is not None:
            lat = filters["lat"]
            lng = filters["lng"]
            radius_km = filters.get("radius_km", 50)
            lat_delta = radius_km / 111.32
            lng_delta = radius_km / (111.32 * max(math.cos(math.radians(lat)), 1e-6))
            candidates = listings.filter(
                supplier__city__latitude__isnull=False,
                supplier__city__longitude__isnull=False,
                supplier__city__latitude__range=(lat - lat_delta, lat + lat_delta),
                supplier__city__longitude__range=(lng - lng_delta, lng + lng_delta),
            ).values_list("id", "supplier__city__latitude", "supplier__city__longitude")

            lat1 = math.radians(lat)
            matching_ids = []
            for lid, c_lat, c_lng in candidates:
                lat2 = math.radians(float(c_lat))
                dlat = lat2 - lat1
                dlng = math.radians(float(c_lng) - lng)
                a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
                dist_km = 6371.0 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
                if dist_km <= radius_km:
                    matching_ids.append(lid)
            listings = listings.filter(id__in=matching_ids)

        order = {"newest": "-created_at", "price_low": "price", "price_high": "-price"}[filters["sort"]]
        listings = with_supplier_rating(listings.distinct().order_by(order, "-id"))
        return page_response(listings, PublicListingCardSerializer, filters, request)


class BrowseListingDetailAPIView(APIView):
    """
    #C  POST /api/v1/browse/listings/detail/  {"id", "state_id"?, "city_id"?}  -> 404 if the listing is not visible.
    "similar" = up to 6 other live listings in the same category, in the chosen city / state when sent.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = BrowseDetailInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data

        listing = get_object_or_404(
            with_supplier_rating(services.visible_listings())
            .select_related("category", "supplier__user", "supplier__city__state")
            .prefetch_related("media", "event_types", "cities__state"),
            pk=filters["id"],
        )
        similar_ids = (
            filter_by_location(services.visible_listings(), filters, "cities")
            .filter(category_id=listing.category_id)
            .exclude(pk=listing.pk)
            .order_by("-created_at", "-id")
            .values_list("id", flat=True)
            .distinct()[:6]
        )
        similar = with_supplier_rating(
            services.visible_listings().filter(pk__in=list(similar_ids))
            .select_related("category", "supplier__city").prefetch_related("media")
            .order_by("-created_at", "-id")
        )
        context = {"request": request, "similar": similar}
        return Response(PublicListingDetailSerializer(listing, context=context).data)
