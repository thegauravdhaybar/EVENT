"""
Load the official India Post "All India Pincode Directory" into the location master.

Every row of the directory is one post office:
    pincode, officename, district, statename (+ other columns we do not need)

What we store:
    State   <- statename  (matched to the 36 states / UTs, old spellings included)
    City    <- district   (one City per district of a state; existing cities with the same
                           name are kept and reused, e.g. "Pune" from seed_catalog)
    Pincode <- pincode + city + area_name (the post office name without "B.O" / "S.O" / "H.O")

Safe to run again and again: only missing rows are added, nothing is changed or deleted.
Used by `python manage.py load_pincodes` (see that command for the file / download options).
"""
import csv
import io
import json
import re
import time
import urllib.parse
import urllib.request

from django.db import transaction

from .india_states import INDIA_STATES
from .models import PINCODE_REGEX, City, Pincode, State

# Directory spellings that differ from our state names.
STATE_ALIASES = {
    "chattisgarh": "Chhattisgarh",
    "chhatisgarh": "Chhattisgarh",
    "orissa": "Odisha",
    "pondicherry": "Puducherry",
    "uttaranchal": "Uttarakhand",
    "telengana": "Telangana",
    "new delhi": "Delhi",
    "nct of delhi": "Delhi",
    "delhi ut": "Delhi",
    "dadra and nagar haveli": "Dadra and Nagar Haveli and Daman and Diu",
    "daman and diu": "Dadra and Nagar Haveli and Daman and Diu",
    "dadra nagar haveli": "Dadra and Nagar Haveli and Daman and Diu",
    "andaman and nicobar": "Andaman and Nicobar Islands",
    "andaman nicobar islands": "Andaman and Nicobar Islands",
}

# Column names used by the different versions of the directory (compared without "_" or spaces).
COLUMNS = {
    "pincode": ("pincode", "pin", "pincodes"),
    "area": ("officename", "office", "areaname", "postoffice", "postofficename"),
    "district": ("district", "districtname", "city", "cityname"),
    "state": ("statename", "state"),
}

OFFICE_SUFFIX = re.compile(r"\s+(b\.?\s?o|s\.?\s?o|h\.?\s?o|e\.?\s?d\.?\s?b\.?\s?o)\.?\s*$", re.IGNORECASE)
SMALL_WORDS = {"and", "of", "the", "on", "in", "at"}

DEFAULT_RESOURCE_ID = "5c2f62fe-5afa-4119-a499-fec9d604d5bd"  # data.gov.in: All India Pincode Directory


def _key(text):
    return re.sub(r"[\s_]+", "", (text or "").strip().lower())


def _norm(text):
    text = (text or "").replace("&", " and ").lower()
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[4:] if text.startswith("the ") else text


def nice_name(text, max_length=100):
    """'PUNE CITY' -> 'Pune City', 'NORTH AND MIDDLE ANDAMAN' -> 'North and Middle Andaman'."""
    words = re.sub(r"\s+", " ", (text or "").strip()).split(" ")
    out = []
    for index, word in enumerate(words):
        lower = word.lower()
        if index and lower in SMALL_WORDS:
            out.append(lower)
        elif "." in word.strip("."):  # abbreviations: G.P.O., M.I.D.C.
            out.append(word.upper())
        else:
            out.append("-".join(part[:1].upper() + part[1:].lower() for part in word.split("-")))
    return " ".join(out)[:max_length].strip()


def area_name(officename):
    """'Baner S.O' -> 'Baner', 'Pune City H.O' -> 'Pune City'."""
    return nice_name(OFFICE_SUFFIX.sub("", (officename or "").strip()), 150)


def state_lookup():
    """normalised name -> State. Creates any of the 36 states that are missing."""
    by_name = {_norm(state.name): state for state in State.objects.all()}
    for name, code, gst_code in INDIA_STATES:
        if _norm(name) not in by_name:
            state = State.objects.filter(code=code).first() or State.objects.create(
                name=name, code=code, gst_code=gst_code
            )
            by_name[_norm(name)] = state
    for alias, name in STATE_ALIASES.items():
        by_name.setdefault(_norm(alias), by_name.get(_norm(name)))
    return by_name


def pick(row, field):
    keys = {_key(key): value for key, value in row.items() if key}
    for name in COLUMNS[field]:
        if name in keys and keys[name] not in (None, ""):
            return str(keys[name]).strip()
    return ""


# ---------------------------------------------------------------------------
# Reading the data
# ---------------------------------------------------------------------------

def read_file(path):
    """Rows (dicts) from the directory CSV downloaded from data.gov.in. Any common encoding."""
    with open(path, "rb") as handle:
        raw = handle.read()
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    return list(csv.DictReader(io.StringIO(text)))


def fetch_rows(api_key, resource_id=DEFAULT_RESOURCE_ID, page_size=1000, log=print, opener=None):
    """
    Download every row with the data.gov.in API (free key from https://data.gov.in, "My Account").
    About 165,000 rows = about 165 calls. Retries each call 3 times.
    """
    opener = opener or urllib.request.urlopen
    rows, offset, total = [], 0, None
    while total is None or offset < total:
        query = urllib.parse.urlencode(
            {"api-key": api_key, "format": "json", "offset": offset, "limit": page_size}
        )
        url = f"https://api.data.gov.in/resource/{resource_id}?{query}"
        for attempt in range(3):
            try:
                with opener(url, timeout=60) as response:
                    data = json.loads(response.read().decode("utf-8"))
                break
            except Exception as problem:  # network hiccup: wait and retry
                if attempt == 2:
                    raise RuntimeError(f"Download stopped at row {offset}: {problem}") from problem
                time.sleep(3 * (attempt + 1))
        records = data.get("records") or []
        total = int(data.get("total") or 0)
        if not records:
            break
        rows.extend(records)
        offset += len(records)
        log(f"  downloaded {offset} / {total}")
    return rows


# ---------------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------------

def import_rows(rows, dry_run=False, batch_size=2000):
    """
    Add the missing cities (districts) and pincodes. Returns a summary dict:
    {"rows", "skipped_bad_pincode", "skipped_unknown_state", "unknown_states",
     "cities_created", "pincodes_created", "pincodes_existing", "dry_run"}
    """
    summary = {
        "rows": len(rows), "skipped_bad_pincode": 0, "skipped_missing_district": 0,
        "skipped_unknown_state": 0, "unknown_states": [], "cities_created": 0,
        "pincodes_created": 0, "pincodes_existing": 0, "dry_run": dry_run,
    }
    unknown = set()
    pincode_re = re.compile(PINCODE_REGEX)

    with transaction.atomic():
        states = state_lookup()
        cities = {(city.state_id, city.name.lower()): city for city in City.objects.all()}
        existing = set(
            (code, city_id, area.lower())
            for code, city_id, area in Pincode.objects.values_list("code", "city_id", "area_name")
        )

        wanted = []  # (code, (state_id, city name), city display name, area)
        for row in rows:
            code = re.sub(r"\D", "", pick(row, "pincode"))
            if not pincode_re.match(code):
                summary["skipped_bad_pincode"] += 1
                continue
            state_text = pick(row, "state")
            state = states.get(_norm(state_text))
            if state is None:
                summary["skipped_unknown_state"] += 1
                unknown.add(state_text or "(empty)")
                continue
            district = nice_name(pick(row, "district"))
            if not district:
                summary["skipped_missing_district"] += 1
                continue
            wanted.append((code, state, district, area_name(pick(row, "area"))))

        new_cities = {}
        for _, state, district, _ in wanted:
            key = (state.pk, district.lower())
            if key not in cities and key not in new_cities:
                new_cities[key] = City(name=district, state=state)
        summary["cities_created"] = len(new_cities)
        if not dry_run and new_cities:
            City.objects.bulk_create(new_cities.values(), batch_size=batch_size, ignore_conflicts=True)
            cities = {(city.state_id, city.name.lower()): city for city in City.objects.all()}

        new_pincodes, seen = [], set()
        for code, state, district, area in wanted:
            city = cities.get((state.pk, district.lower()))
            city_id = city.pk if city is not None else None
            key = (code, city_id, area.lower())
            if city_id is not None and key in existing:
                summary["pincodes_existing"] += 1
                continue
            if (code, state.pk, district.lower(), area.lower()) in seen:
                continue  # same office twice in the file
            seen.add((code, state.pk, district.lower(), area.lower()))
            summary["pincodes_created"] += 1
            if not dry_run:
                new_pincodes.append(Pincode(code=code, city=city, area_name=area))
            if len(new_pincodes) >= batch_size:
                Pincode.objects.bulk_create(new_pincodes, ignore_conflicts=True)
                new_pincodes = []
        if new_pincodes:
            Pincode.objects.bulk_create(new_pincodes, ignore_conflicts=True)
        if dry_run:
            transaction.set_rollback(True)  # a dry run saves nothing (not even missing states)

    summary["unknown_states"] = sorted(unknown)
    return summary
