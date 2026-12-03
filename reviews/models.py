"""
Reviews: the customer rates a connected supplier after the event.

One review per connection (one supplier for one service of one request).
The review is also the delivery check: "Was it delivered?" = No opens a
support ticket for admin straight away (support.Ticket, category DELIVERY).

A review can be written once the request is COMPLETED. Requests complete by
themselves the day after the event date, so nobody has to tap "done".
"""
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Review(models.Model):
    connection = models.OneToOneField(
        "event_requests.Connection", on_delete=models.CASCADE, related_name="review"
    )
    request = models.ForeignKey("event_requests.EventRequest", on_delete=models.CASCADE, related_name="reviews")
    supplier = models.ForeignKey("accounts.SupplierProfile", on_delete=models.CASCADE, related_name="reviews")
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reviews")
    listing = models.ForeignKey(
        "listings.Listing", on_delete=models.SET_NULL, null=True, blank=True, related_name="reviews"
    )
    rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    comment = models.TextField(blank=True)
    delivered = models.BooleanField(default=True)
    supplier_reply = models.TextField(blank=True)
    replied_at = models.DateTimeField(null=True, blank=True)
    # Admin can hide abusive / fake reviews. Hidden reviews do not count in the rating.
    is_hidden = models.BooleanField(default=False, db_index=True)
    hidden_reason = models.CharField(max_length=500, blank=True)
    hidden_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["supplier", "is_hidden"])]

    def __str__(self):
        return f"{self.rating}* for {self.supplier} by {self.customer}"
