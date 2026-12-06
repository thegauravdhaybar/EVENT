"""
Location master, managed by admin and read by everyone: State -> City -> Pincode.

These models were in the events app until batch 10. The tables keep their old
names (events_state, events_city, events_pincode), so moving them changed no data.
"""
from django.core.validators import RegexValidator
from django.db import models

# An Indian PIN code: 6 digits, the first is not 0.
PINCODE_REGEX = r"^[1-9][0-9]{5}$"
pincode_validator = RegexValidator(PINCODE_REGEX, "Enter a valid 6-digit pincode.")


class State(models.Model):
    """A state or union territory. code = GST short code (MH), gst_code = 2-digit GST code (27)."""

    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=5, unique=True)
    gst_code = models.CharField(max_length=2, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "events_state"  # table made in batch 7, kept when the model moved here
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
        db_table = "events_city"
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
        db_table = "events_pincode"
        ordering = ["code", "area_name"]
        constraints = [
            models.UniqueConstraint(fields=["code", "city", "area_name"], name="unique_pincode_area_per_city"),
        ]

    def __str__(self):
        return f"{self.code} {self.area_name}".strip()
