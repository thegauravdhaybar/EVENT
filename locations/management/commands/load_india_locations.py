import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection, transaction

from locations.models import City, District, Pincode, State, Taluka


def _to_decimal(val):
    if not val:
        return None
    try:
        return Decimal(val.strip())
    except InvalidOperation:
        return None


class Command(BaseCommand):
    help = "Delete existing location data, reset IDs to 1, and import India locations from CSV."

    def add_arguments(self, parser):
        parser.add_argument(
            "--file",
            default=str(Path(settings.BASE_DIR) / "data" / "location_master_20261218_pincodes.csv"),
            help="Path to the CSV file.",
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=5000,
            help="Bulk insert batch size.",
        )

    def handle(self, *args, **options):
        csv_path = Path(options["file"])
        batch_size = options["batch_size"]
        if not csv_path.exists():
            self.stderr.write(self.style.ERROR(f"CSV file not found: {csv_path}"))
            return

        self.stdout.write("Deleting existing location records and resetting IDs...")
        tables = [
            Pincode._meta.db_table,
            City._meta.db_table,
            Taluka._meta.db_table,
            District._meta.db_table,
            State._meta.db_table,
        ]
        with connection.cursor() as cursor:
            if connection.vendor == "mysql":
                cursor.execute("SET FOREIGN_KEY_CHECKS = 0")
                try:
                    for table in tables:
                        cursor.execute(f"TRUNCATE TABLE `{table}`")
                finally:
                    cursor.execute("SET FOREIGN_KEY_CHECKS = 1")
            elif connection.vendor == "sqlite":
                cursor.execute("PRAGMA foreign_keys = OFF")
                try:
                    for table in tables:
                        cursor.execute(f'DELETE FROM "{table}"')
                        cursor.execute("DELETE FROM sqlite_sequence WHERE name = %s", [table])
                finally:
                    cursor.execute("PRAGMA foreign_keys = ON")

        states_cache = {}
        districts_cache = {}
        talukas_cache = {}
        cities_batch = []
        total_cities = 0

        self.stdout.write(f"Importing from {csv_path} ...")
        with open(csv_path, mode="r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                state_name = (row.get("state_name") or "").strip()
                if not state_name:
                    continue
                if state_name not in states_cache:
                    code = (row.get("state_id") or state_name[:5]).strip()[:5]
                    # Ensure unique code
                    base_code = code
                    idx = 1
                    while any(s.code == code for s in states_cache.values()):
                        code = f"{base_code[:3]}{idx}"
                        idx += 1
                    state = State.objects.create(name=state_name, code=code)
                    states_cache[state_name] = state
                state = states_cache[state_name]

                district_name = (row.get("district_name") or "").strip() or "Unknown"
                d_key = (state.pk, district_name)
                if d_key not in districts_cache:
                    district = District.objects.create(name=district_name, state=state)
                    districts_cache[d_key] = district
                district = districts_cache[d_key]

                taluka_name = (row.get("taluka_name") or "").strip()
                taluka = None
                if taluka_name:
                    t_key = (district.pk, taluka_name)
                    if t_key not in talukas_cache:
                        taluka = Taluka.objects.create(name=taluka_name, district=district)
                        talukas_cache[t_key] = taluka
                    taluka = talukas_cache[t_key]

                locality = (row.get("locality") or "").strip() or (row.get("office_name") or "").strip() or district_name
                cities_batch.append(
                    City(
                        name=locality[:150],
                        state=state,
                        district=district,
                        taluka=taluka,
                        pincode=(row.get("pincode") or "").strip()[:6],
                        office_name=(row.get("office_name") or "").strip()[:150],
                        office_type=(row.get("office_type") or "").strip()[:20],
                        office_type_label=(row.get("office_type_label") or "").strip()[:50],
                        is_delivery=(row.get("is_delivery") or "").strip()[:10],
                        head_office=(row.get("head_office") or "").strip()[:150],
                        division=(row.get("division") or "").strip()[:150],
                        region=(row.get("region") or "").strip()[:150],
                        circle=(row.get("circle") or "").strip()[:150],
                        latitude=_to_decimal(row.get("latitude")),
                        longitude=_to_decimal(row.get("longitude")),
                    )
                )
                if len(cities_batch) >= batch_size:
                    City.objects.bulk_create(cities_batch)
                    total_cities += len(cities_batch)
                    cities_batch.clear()

        if cities_batch:
            City.objects.bulk_create(cities_batch)
            total_cities += len(cities_batch)

        self.stdout.write(
            self.style.SUCCESS(
                f"Imported {len(states_cache)} states, {len(districts_cache)} districts, "
                f"{len(talukas_cache)} talukas, {total_cities} cities/localities."
            )
        )
