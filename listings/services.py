"""
Listing rules. Views stay small and call these functions.
"""
import uuid

from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone
from rest_framework import serializers

from accounts.models import SupplierProfile
from subscriptions.services import active_subscriptions, get_current_subscription

from .models import Listing, ListingMedia

# Statuses that use one place of the plan's "max active listings".
COUNTED_STATUSES = (Listing.Status.PENDING_APPROVAL, Listing.Status.APPROVED)

CONTENT_TYPES = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "mp4": "video/mp4",
}


# ---------------------------------------------------------------------------
# What customers can see
# ---------------------------------------------------------------------------

def visible_listings():
    """Listings customers may see right now (see the rules in models.py)."""
    running_plan = active_subscriptions().filter(supplier=OuterRef("supplier"))
    return Listing.objects.filter(
        status=Listing.Status.APPROVED,
        supplier__approval_status=SupplierProfile.ApprovalStatus.APPROVED,
        supplier__user__is_active=True,
        category__is_active=True,
    ).filter(Exists(running_plan))


def count_active_listings(supplier, exclude_id=None):
    listings = Listing.objects.filter(supplier=supplier, status__in=COUNTED_STATUSES)
    if exclude_id:
        listings = listings.exclude(pk=exclude_id)
    return listings.count()


# ---------------------------------------------------------------------------
# Publishing rules
# ---------------------------------------------------------------------------

def check_can_publish(listing):
    """
    Raise a clear error when the supplier may not publish this listing:
    supplier not approved, no running plan, or plan limit reached.
    """
    supplier = listing.supplier
    if supplier.approval_status != SupplierProfile.ApprovalStatus.APPROVED:
        raise serializers.ValidationError(
            {"non_field_errors": ["Your business profile must be approved by admin first."]}
        )

    subscription = get_current_subscription(supplier)
    if subscription is None:
        raise serializers.ValidationError(
            {"non_field_errors": ["You need an active subscription plan to publish listings."]}
        )

    used = count_active_listings(supplier, exclude_id=listing.pk)
    if used >= subscription.max_active_listings:
        raise serializers.ValidationError(
            {"non_field_errors": [
                f"Your plan allows {subscription.max_active_listings} active listings. "
                "Pause another listing or upgrade your plan."
            ]}
        )


def submit_listing(listing):
    if listing.status not in (Listing.Status.DRAFT, Listing.Status.REJECTED):
        raise serializers.ValidationError(
            {"non_field_errors": [f"A {listing.status} listing cannot be submitted."]}
        )
    if not listing.media.filter(media_type=ListingMedia.MediaType.IMAGE).exists():
        raise serializers.ValidationError({"non_field_errors": ["Add at least one photo before submitting."]})

    with transaction.atomic():
        # Lock the supplier so two submits at once cannot pass the plan limit.
        SupplierProfile.objects.select_for_update().get(pk=listing.supplier_id)
        check_can_publish(listing)
        listing.status = Listing.Status.PENDING_APPROVAL
        listing.status_reason = ""
        listing.submitted_at = timezone.now()
        listing.save(update_fields=["status", "status_reason", "submitted_at", "updated_at"])


def pause_listing(listing):
    if listing.status != Listing.Status.APPROVED:
        raise serializers.ValidationError({"non_field_errors": ["Only an APPROVED listing can be paused."]})
    listing.status = Listing.Status.PAUSED
    listing.save(update_fields=["status", "updated_at"])


def resume_listing(listing):
    if listing.status != Listing.Status.PAUSED:
        raise serializers.ValidationError({"non_field_errors": ["Only a PAUSED listing can be resumed."]})
    with transaction.atomic():
        SupplierProfile.objects.select_for_update().get(pk=listing.supplier_id)
        check_can_publish(listing)
        listing.status = Listing.Status.APPROVED
        listing.save(update_fields=["status", "updated_at"])


def back_to_draft_if_live(listing):
    """Content changed on a checked listing -> admin must check it again."""
    if listing.status in (Listing.Status.APPROVED, Listing.Status.PAUSED):
        listing.status = Listing.Status.DRAFT
        listing.save(update_fields=["status", "updated_at"])


# ---------------------------------------------------------------------------
# Media files
# ---------------------------------------------------------------------------

def detect_media_type(uploaded_file):
    """Return "jpg", "png", "webp", "mp4" or None, from the file's first bytes."""
    head = uploaded_file.read(16)
    uploaded_file.seek(0)

    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "webp"
    if head[4:8] == b"ftyp":
        return "mp4"
    return None


def add_media(listing, *, uploaded_file, caption=""):
    file_type = detect_media_type(uploaded_file)
    if file_type is None:
        raise serializers.ValidationError({"file": ["Only JPG, PNG, WEBP photos and MP4 videos are allowed."]})

    if file_type == "mp4":
        media_type, max_mb, max_count = (
            ListingMedia.MediaType.VIDEO, settings.LISTING_VIDEO_MAX_MB, settings.LISTING_MAX_VIDEOS,
        )
    else:
        media_type, max_mb, max_count = (
            ListingMedia.MediaType.IMAGE, settings.LISTING_IMAGE_MAX_MB, settings.LISTING_MAX_IMAGES,
        )

    if uploaded_file.size > max_mb * 1024 * 1024:
        raise serializers.ValidationError({"file": [f"File is too big. Maximum size is {max_mb} MB."]})
    if listing.media.filter(media_type=media_type).count() >= max_count:
        raise serializers.ValidationError(
            {"file": [f"A listing can have at most {max_count} {media_type.lower()}s."]}
        )

    media = ListingMedia(
        listing=listing,
        media_type=media_type,
        content_type=CONTENT_TYPES[file_type],
        size_bytes=uploaded_file.size,
        caption=caption,
        sort_order=listing.media.count(),
        # The first photo becomes the cover automatically.
        is_cover=(media_type == ListingMedia.MediaType.IMAGE and not listing.media.filter(is_cover=True).exists()),
    )
    file_name = f"{media_type.lower()}_{uuid.uuid4().hex[:8]}.{file_type}"
    media.file.save(file_name, uploaded_file, save=True)

    back_to_draft_if_live(listing)
    return media


def delete_media(media):
    listing = media.listing
    was_cover = media.is_cover
    media.file.delete(save=False)
    media.delete()

    if was_cover:
        next_photo = listing.media.filter(media_type=ListingMedia.MediaType.IMAGE).first()
        if next_photo:
            next_photo.is_cover = True
            next_photo.save(update_fields=["is_cover", "updated_at"])
    back_to_draft_if_live(listing)


def set_cover(media):
    if media.media_type != ListingMedia.MediaType.IMAGE:
        raise serializers.ValidationError({"id": ["Only a photo can be the cover."]})
    with transaction.atomic():
        media.listing.media.filter(is_cover=True).update(is_cover=False)
        media.is_cover = True
        media.save(update_fields=["is_cover", "updated_at"])


def reorder_media(listing, media_ids):
    """media_ids must contain every media id of the listing, in the new order."""
    current_ids = set(listing.media.values_list("id", flat=True))
    if set(media_ids) != current_ids or len(media_ids) != len(current_ids):
        raise serializers.ValidationError({"media_ids": ["Send every media id of this listing exactly once."]})

    with transaction.atomic():
        for position, media_id in enumerate(media_ids):
            ListingMedia.objects.filter(pk=media_id).update(sort_order=position)


def delete_listing(listing):
    for media in listing.media.all():
        media.file.delete(save=False)
    listing.delete()


# ---------------------------------------------------------------------------
# Admin review
# ---------------------------------------------------------------------------

def review_listing(listing, *, approve, admin_user, reason=""):
    before = {"status": listing.status, "status_reason": listing.status_reason}
    listing.status = Listing.Status.APPROVED if approve else Listing.Status.REJECTED
    listing.status_reason = reason
    listing.reviewed_at = timezone.now()
    listing.reviewed_by = admin_user
    listing.save(update_fields=["status", "status_reason", "reviewed_at", "reviewed_by", "updated_at"])
    after = {"status": listing.status, "status_reason": listing.status_reason}
    return before, after
