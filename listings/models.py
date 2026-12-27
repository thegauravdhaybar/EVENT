"""
Supplier listings (services with price, photos and videos).

Status flow:
    DRAFT --submit--> PENDING_APPROVAL --admin approve--> APPROVED --pause--> PAUSED
                                       --admin reject---> REJECTED            --resume--> APPROVED
    Editing an APPROVED or PAUSED listing sends it back to DRAFT (admin checks it again).

Customers see a listing only when ALL are true:
    listing APPROVED, supplier APPROVED and active, category active,
    supplier has a subscription running right now.
"""
from django.conf import settings
from django.db import models


class Listing(models.Model):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        PENDING_APPROVAL = "PENDING_APPROVAL", "Pending approval"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        PAUSED = "PAUSED", "Paused"

    class PriceUnit(models.TextChoices):
        PER_EVENT = "PER_EVENT", "Per event"
        PER_DAY = "PER_DAY", "Per day"
        PER_HOUR = "PER_HOUR", "Per hour"
        PER_PLATE = "PER_PLATE", "Per plate"
        PER_PACKAGE = "PER_PACKAGE", "Per package"

    supplier = models.ForeignKey(
        "accounts.SupplierProfile",
        on_delete=models.CASCADE,
        related_name="listings",
    )
    category = models.ForeignKey("events.Category", on_delete=models.PROTECT, related_name="listings")
    title = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    price_unit = models.CharField(max_length=12, choices=PriceUnit.choices, default=PriceUnit.PER_EVENT)
    event_types = models.ManyToManyField("events.EventType", blank=True, related_name="listings")
    cities = models.ManyToManyField("locations.City", blank=True, related_name="listings")
    serves_all_cities = models.BooleanField(default=False)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT, db_index=True)
    # Admin's reason for the last reject, shown to the supplier.
    status_reason = models.TextField(blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    is_package = models.BooleanField(default=False)
    package_businesses = models.JSONField(default=list, blank=True)
    business_index = models.PositiveIntegerField(null=True, blank=True)
    business_category = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "category"]),
            models.Index(fields=["price"]),
        ]

    def __str__(self):
        return self.title


def listing_media_path(media, filename):
    """Each listing gets its own folder: listings/listing12/<filename>"""
    return f"listings/listing{media.listing_id}/{filename}"


class ListingMedia(models.Model):
    class MediaType(models.TextChoices):
        IMAGE = "IMAGE", "Image"
        VIDEO = "VIDEO", "Video"

    listing = models.ForeignKey(Listing, on_delete=models.CASCADE, related_name="media")
    media_type = models.CharField(max_length=5, choices=MediaType.choices)
    # Saved as "listings/listing<id>/<image|video>_<random>.<ext>". Only the path is in MySQL.
    file = models.FileField(upload_to=listing_media_path, max_length=255)
    content_type = models.CharField(max_length=100)
    size_bytes = models.PositiveIntegerField()
    caption = models.CharField(max_length=200, blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    is_cover = models.BooleanField(default=False)
    is_package = models.BooleanField(default=False)
    package_businesses = models.JSONField(default=list, blank=True)
    business_index = models.PositiveIntegerField(null=True, blank=True)
    business_category = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self):
        return f"{self.listing} - {self.media_type}"
