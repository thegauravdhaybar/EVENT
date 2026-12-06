"""
Fill the catalog with starting data: categories, event types, all 36 Indian
states / UTs (with GST codes) and a few starting cities. Safe to run many
times; existing rows are left as they are. Load the full city and pincode
lists with the admin bulk / CSV upload APIs.

    python manage.py seed_catalog
"""
from django.core.management.base import BaseCommand

from events.models import Category, EventType
from locations.india_states import INDIA_STATES
from locations.models import City, State

CATEGORIES = [
    "Photography", "Videography", "Band", "DJ", "Decoration", "Catering",
    "Venue", "Makeup", "Mehendi", "Lighting", "Tent and Mandap", "Invitation Cards",
]

EVENT_TYPES = [
    "Marriage", "Engagement", "Birthday", "Anniversary", "Naming Ceremony",
    "Housewarming", "Corporate Event", "Religious Function",
]

# (city, state code)
CITIES = [
    ("Mumbai", "MH"), ("Pune", "MH"), ("Nagpur", "MH"), ("Nashik", "MH"),
    ("Aurangabad", "MH"), ("Kolhapur", "MH"), ("Thane", "MH"), ("Solapur", "MH"),
]


class Command(BaseCommand):
    help = "Create default categories, event types, states and cities."

    def handle(self, *args, **options):
        created = 0
        for order, name in enumerate(CATEGORIES, start=1):
            _, is_new = Category.objects.get_or_create(name=name, defaults={"sort_order": order})
            created += is_new
        for order, name in enumerate(EVENT_TYPES, start=1):
            _, is_new = EventType.objects.get_or_create(name=name, defaults={"sort_order": order})
            created += is_new
        for name, code, gst_code in INDIA_STATES:
            exists = State.objects.filter(code=code).exists() or State.objects.filter(name__iexact=name).exists()
            if not exists:
                State.objects.create(name=name, code=code, gst_code=gst_code)
                created += 1
        for name, code in CITIES:
            state = State.objects.filter(code=code).first()
            if state is not None:
                _, is_new = City.objects.get_or_create(name=name, state=state)
                created += is_new

        self.stdout.write(self.style.SUCCESS(f"Catalog ready. {created} new rows added."))
