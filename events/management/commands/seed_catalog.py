"""
Fill the catalog with starting data. Safe to run many times; existing rows
are left as they are.

    python manage.py seed_catalog
"""
from django.core.management.base import BaseCommand

from events.models import Category, City, EventType

CATEGORIES = [
    "Photography", "Videography", "Band", "DJ", "Decoration", "Catering",
    "Venue", "Makeup", "Mehendi", "Lighting", "Tent and Mandap", "Invitation Cards",
]

EVENT_TYPES = [
    "Marriage", "Engagement", "Birthday", "Anniversary", "Naming Ceremony",
    "Housewarming", "Corporate Event", "Religious Function",
]

CITIES = [
    ("Mumbai", "Maharashtra"), ("Pune", "Maharashtra"), ("Nagpur", "Maharashtra"),
    ("Nashik", "Maharashtra"), ("Aurangabad", "Maharashtra"), ("Kolhapur", "Maharashtra"),
    ("Thane", "Maharashtra"), ("Solapur", "Maharashtra"),
]


class Command(BaseCommand):
    help = "Create default categories, event types and cities."

    def handle(self, *args, **options):
        created = 0
        for order, name in enumerate(CATEGORIES, start=1):
            _, is_new = Category.objects.get_or_create(name=name, defaults={"sort_order": order})
            created += is_new
        for order, name in enumerate(EVENT_TYPES, start=1):
            _, is_new = EventType.objects.get_or_create(name=name, defaults={"sort_order": order})
            created += is_new
        for name, state in CITIES:
            _, is_new = City.objects.get_or_create(name=name, state=state)
            created += is_new

        self.stdout.write(self.style.SUCCESS(f"Catalog ready. {created} new rows added."))
