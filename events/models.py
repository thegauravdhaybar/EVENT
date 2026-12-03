"""
Catalog master data, managed by admin and read by everyone:
Category (Photography, Band...), EventType (Marriage, Birthday...) and the
location master: State -> City -> Pincode.
"""
from django.core.validators import RegexValidator
from django.db import models

# An Indian PIN code: 6 digits, the first is not 0.
PINCODE_REGEX = r"^[1-9][0-9]{5}$"
pincode_validator = RegexValidator(PINCODE_REGEX, "Enter a valid 6-digit pincode.")


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.CharField(max_length=255, blank=True)
    icon = models.CharField(max_length=100, blank=True)  # icon name used by the apps
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name


class EventType(models.Model):
    name = models.CharField(max_length=100, unique=True)
    icon = models.CharField(max_length=100, blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name


class State(models.Model):
    """A state or union territory. code = GST short code (MH), gst_code = 2-digit GST code (27)."""

    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=5, unique=True)
    gst_code = models.CharField(max_length=2, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class City(models.Model):
    name = models.CharField(max_length=100)
    state = models.ForeignKey(State, on_delete=models.PROTECT, related_name="cities")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "cities"
        constraints = [
            models.UniqueConstraint(fields=["name", "state"], name="unique_city_name_per_state"),
        ]

    def __str__(self):
        return f"{self.name}, {self.state.name}"


class Pincode(models.Model):
    """
    A PIN code in a city. One PIN can cover several areas (post offices), so
    area_name is part of the key: (code, city, area_name) is unique.
    """

    code = models.CharField(max_length=6, validators=[pincode_validator], db_index=True)
    city = models.ForeignKey(City, on_delete=models.PROTECT, related_name="pincodes")
    area_name = models.CharField(max_length=150, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["code", "area_name"]
        constraints = [
            models.UniqueConstraint(fields=["code", "city", "area_name"], name="unique_pincode_area_per_city"),
        ]

    def __str__(self):
        return f"{self.code} {self.area_name}".strip()
