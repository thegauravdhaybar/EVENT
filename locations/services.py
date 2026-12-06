"""
Location master rules: State -> City -> Pincode.

- check_pincode(): used by event requests and profiles.
- bulk_*(): admin bulk insert, from JSON rows or a CSV file. Rows are added or
  updated ("upsert"), checked first, and saved all together: if any row has an
  error, nothing is saved and every error is returned with its row number.
  dry_run=true only checks.
"""
import csv
import io

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from .models import PINCODE_REGEX, City, Pincode, State

MAX_BULK_ROWS = 25000
TRUE_WORDS = {"1", "true", "yes", "y", "active"}
FALSE_WORDS = {"0", "false", "no", "n", "inactive"}


# ---------------------------------------------------------------------------
# Pincode check (event requests, profiles)
# ---------------------------------------------------------------------------

def check_pincode(pincode, city=None, field="pincode"):
    """
    Validate a pincode typed by a user. Returns it cleaned ("" stays "").

    - Always: 6 digits, first digit not 0.
    - If the master knows this pincode and a city is given, it must belong to
      that city (catches typos like a Mumbai pincode for a Pune event).
    - PINCODE_STRICT=true: the pincode must also exist in the master.
    """
    import re

    pincode = (pincode or "").strip()
    if not pincode:
        return ""
    if not re.match(PINCODE_REGEX, pincode):
        raise serializers.ValidationError({field: ["Enter a valid 6-digit pincode."]})
    known = Pincode.objects.filter(code=pincode, is_active=True)
    if city is not None and known.exists() and not known.filter(city=city).exists():
        other = known.select_related("city").first().city
        raise serializers.ValidationError({field: [f"This pincode is in {other.name}, not {city.name}."]})
    if settings.PINCODE_STRICT and not known.exists():
        raise serializers.ValidationError({field: ["This pincode is not in our list. Check it or contact support."]})
    return pincode


def lookup_pincode(pincode):
    return (
        Pincode.objects.filter(code=pincode, is_active=True, city__is_active=True)
        .select_related("city__state")
        .order_by("area_name")
    )


# ---------------------------------------------------------------------------
# Bulk insert: shared parts
# ---------------------------------------------------------------------------

class BulkErrors(Exception):
    def __init__(self, errors):
        super().__init__("bulk errors")
        self.errors = errors


def read_csv(uploaded_file, max_mb=10):
    """CSV file (UTF-8, Excel BOM ok, first row = column names) -> list of dicts with lower-case keys."""
    if uploaded_file.size > max_mb * 1024 * 1024:
        raise serializers.ValidationError({"file": [f"File is too big. Maximum size is {max_mb} MB."]})
    raw = uploaded_file.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise serializers.ValidationError({"file": ["Save the file as CSV UTF-8 and upload it again."]})
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise serializers.ValidationError({"file": ["The file is empty."]})
    rows = []
    for row in reader:
        clean = {(key or "").strip().lower(): (value or "").strip() for key, value in row.items() if key}
        if any(clean.values()):  # skip empty lines
            rows.append(clean)
    return rows


def _text(row, key, required=True, max_length=150):
    value = str(row.get(key) if row.get(key) is not None else "").strip()
    if required and not value:
        return None, "This field is required."
    if len(value) > max_length:
        return None, f"At most {max_length} characters."
    return value, None


def _bool(row, key="is_active"):
    value = row.get(key)
    if value is None or value == "":
        return True, None
    if isinstance(value, bool):
        return value, None
    text = str(value).strip().lower()
    if text in TRUE_WORDS:
        return True, None
    if text in FALSE_WORDS:
        return False, None
    return None, "Use true or false."


def _check_size(rows):
    if not rows:
        raise serializers.ValidationError({"rows": ["No rows found."]})
    if len(rows) > MAX_BULK_ROWS:
        raise serializers.ValidationError({"rows": [f"At most {MAX_BULK_ROWS} rows at a time. Split the file."]})


def _save(creates, updates, update_fields, dry_run, model):
    if not dry_run:
        with transaction.atomic():
            model.objects.bulk_create(creates, batch_size=1000)
            if updates:
                model.objects.bulk_update(updates, update_fields, batch_size=1000)
    return {"dry_run": dry_run, "total": len(creates) + len(updates), "created": len(creates),
            "updated": len(updates), "errors": []}


def _state_map():
    by_code = {state.code.upper(): state for state in State.objects.all()}
    by_name = {state.name.lower(): state for state in by_code.values()}
    return by_code, by_name


def _find_state(row, by_code, by_name):
    """A row names its state by state_code (MH) or state (Maharashtra)."""
    code = str(row.get("state_code") or "").strip().upper()
    name = str(row.get("state") or "").strip().lower()
    if code:
        return by_code.get(code), None if code in by_code else f"Unknown state_code {code}."
    if name:
        return by_name.get(name), None if name in by_name else f"Unknown state {row.get('state')}."
    return None, "state_code (e.g. MH) is required."


# ---------------------------------------------------------------------------
# States: name, code, gst_code, is_active      (key: code)
# ---------------------------------------------------------------------------

def bulk_states(rows, dry_run=False):
    _check_size(rows)
    by_code, by_name = _state_map()
    errors, creates, updates, seen = [], [], [], set()
    for number, row in enumerate(rows, start=1):
        row_errors = {}
        name, err = _text(row, "name", max_length=100)
        if err:
            row_errors["name"] = [err]
        code, err = _text(row, "code", max_length=5)
        if err:
            row_errors["code"] = [err]
        gst_code, err = _text(row, "gst_code", required=False, max_length=2)
        if err:
            row_errors["gst_code"] = [err]
        elif gst_code and not gst_code.isdigit():
            row_errors["gst_code"] = ["Use the 2-digit GST state code, e.g. 27."]
        is_active, err = _bool(row)
        if err:
            row_errors["is_active"] = [err]
        if not row_errors:
            code = code.upper()
            if code in seen:
                row_errors["code"] = ["This code is twice in the file."]
            seen.add(code)
            other = by_name.get(name.lower())
            if other is not None and other.code.upper() != code:
                row_errors["name"] = [f"{name} already exists with code {other.code}."]
        if row_errors:
            errors.append({"row": number, "errors": row_errors})
            continue
        state = by_code.get(code)
        if state is None:
            creates.append(State(name=name, code=code, gst_code=gst_code, is_active=is_active))
        elif (state.name, state.gst_code, state.is_active) != (name, gst_code, is_active):
            state.name, state.gst_code, state.is_active = name, gst_code, is_active
            state.updated_at = timezone.now()
            updates.append(state)
    if errors:
        raise BulkErrors(errors)
    return _save(creates, updates, ["name", "gst_code", "is_active", "updated_at"], dry_run, State)


# ---------------------------------------------------------------------------
# Cities: name, state_code (or state), is_active      (key: name + state)
# ---------------------------------------------------------------------------

def bulk_cities(rows, dry_run=False):
    _check_size(rows)
    by_code, by_name = _state_map()
    existing = {(city.state_id, city.name.lower()): city for city in City.objects.all()}
    errors, creates, updates, seen = [], [], [], set()
    for number, row in enumerate(rows, start=1):
        row_errors = {}
        name, err = _text(row, "name", max_length=100)
        if err:
            row_errors["name"] = [err]
        state, err = _find_state(row, by_code, by_name)
        if err:
            row_errors["state_code"] = [err]
        is_active, err = _bool(row)
        if err:
            row_errors["is_active"] = [err]
        if not row_errors:
            key = (state.pk, name.lower())
            if key in seen:
                row_errors["name"] = ["This city is twice in the file."]
            seen.add(key)
        if row_errors:
            errors.append({"row": number, "errors": row_errors})
            continue
        city = existing.get(key)
        if city is None:
            creates.append(City(name=name, state=state, is_active=is_active))
        elif (city.name, city.is_active) != (name, is_active):
            city.name, city.is_active = name, is_active
            city.updated_at = timezone.now()
            updates.append(city)
    if errors:
        raise BulkErrors(errors)
    return _save(creates, updates, ["name", "is_active", "updated_at"], dry_run, City)


# ---------------------------------------------------------------------------
# Pincodes: pincode, area_name, city, state_code (or state), is_active
# (key: pincode + city + area_name). The city must exist (add cities first).
# ---------------------------------------------------------------------------

def bulk_pincodes(rows, dry_run=False):
    import re

    _check_size(rows)
    by_code, by_name = _state_map()
    cities = {(city.state_id, city.name.lower()): city for city in City.objects.all()}
    existing = {
        (pincode.code, pincode.city_id, pincode.area_name.lower()): pincode for pincode in Pincode.objects.all()
    }
    errors, creates, updates, seen = [], [], [], set()
    for number, row in enumerate(rows, start=1):
        row_errors = {}
        code, err = _text(row, "pincode", max_length=6)
        if err:
            row_errors["pincode"] = [err]
        elif not re.match(PINCODE_REGEX, code):
            row_errors["pincode"] = ["Enter a valid 6-digit pincode."]
        area_name, err = _text(row, "area_name", required=False, max_length=150)
        if err:
            row_errors["area_name"] = [err]
        city_name, err = _text(row, "city", max_length=100)
        if err:
            row_errors["city"] = [err]
        state, err = _find_state(row, by_code, by_name)
        if err:
            row_errors["state_code"] = [err]
        is_active, err = _bool(row)
        if err:
            row_errors["is_active"] = [err]
        city = None
        if not row_errors:
            city = cities.get((state.pk, city_name.lower()))
            if city is None:
                row_errors["city"] = [f"City {city_name} ({state.code}) does not exist. Add it first."]
        if not row_errors:
            key = (code, city.pk, area_name.lower())
            if key in seen:
                row_errors["pincode"] = ["This pincode + area is twice in the file."]
            seen.add(key)
        if row_errors:
            errors.append({"row": number, "errors": row_errors})
            continue
        pincode = existing.get(key)
        if pincode is None:
            creates.append(Pincode(code=code, city=city, area_name=area_name, is_active=is_active))
        elif (pincode.area_name, pincode.is_active) != (area_name, is_active):
            pincode.area_name, pincode.is_active = area_name, is_active
            pincode.updated_at = timezone.now()
            updates.append(pincode)
    if errors:
        raise BulkErrors(errors)
    return _save(creates, updates, ["area_name", "is_active", "updated_at"], dry_run, Pincode)


# ---------------------------------------------------------------------------
# Sample CSV files (header + example rows)
# ---------------------------------------------------------------------------

SAMPLES = {
    "states": (
        ["name", "code", "gst_code", "is_active"],
        [["Maharashtra", "MH", "27", "true"], ["Goa", "GA", "30", "true"]],
    ),
    "cities": (
        ["name", "state_code", "is_active"],
        [["Pune", "MH", "true"], ["Panaji", "GA", "true"]],
    ),
    "pincodes": (
        ["pincode", "area_name", "city", "state_code", "is_active"],
        [["411045", "Baner", "Pune", "MH", "true"], ["411001", "Pune GPO", "Pune", "MH", "true"]],
    ),
}

BULK = {"states": bulk_states, "cities": bulk_cities, "pincodes": bulk_pincodes}


# ---------------------------------------------------------------------------
# Site-wide location filter (state -> city dropdowns on every page)
# ---------------------------------------------------------------------------

class LocationFilterInputSerializer(serializers.Serializer):
    """
    Add to any search input: {"state_id"?, "city_id"?}. Both optional.
    city_id wins (it is the narrower one). When both are sent, the city must be
    in that state.
    """

    state_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    city_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        state_id, city_id = attrs.get("state_id"), attrs.get("city_id")
        if state_id and city_id and not City.objects.filter(pk=city_id, state_id=state_id).exists():
            raise serializers.ValidationError({"city_id": ["This city is not in the chosen state."]})
        return attrs


def filter_by_location(queryset, filters, city_field):
    """
    Filter by the chosen state / city. city_field is the path to the City link,
    e.g. "cities" (listings serve many cities), "city" (requests), "supplier__city".
    Call .distinct() afterwards when city_field crosses a many-to-many.
    """
    if filters.get("city_id"):
        return queryset.filter(**{f"{city_field}__id": filters["city_id"]})
    if filters.get("state_id"):
        return queryset.filter(**{f"{city_field}__state_id": filters["state_id"]})
    return queryset
