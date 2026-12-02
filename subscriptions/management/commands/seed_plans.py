"""
Create starter subscription plans (safe to run many times).

    python manage.py seed_plans

Edit prices and limits later from the admin panel.
"""
from decimal import Decimal

from django.core.management.base import BaseCommand

from subscriptions.models import SubscriptionPlan

PLANS = [
    # name, months, price (Rs), max active listings, featured
    ("Basic - 1 Month", 1, Decimal("499.00"), 3, False),
    ("Standard - 3 Months", 3, Decimal("1299.00"), 10, False),
    ("Premium - 6 Months", 6, Decimal("2499.00"), 25, True),
    ("Premium - 12 Months", 12, Decimal("4499.00"), 50, True),
]


class Command(BaseCommand):
    help = "Create starter subscription plans."

    def handle(self, *args, **options):
        created = 0
        for order, (name, months, price, limit, featured) in enumerate(PLANS, start=1):
            _, is_new = SubscriptionPlan.objects.get_or_create(
                name=name,
                defaults={
                    "duration_months": months,
                    "price": price,
                    "max_active_listings": limit,
                    "is_featured": featured,
                    "sort_order": order,
                },
            )
            created += is_new
        self.stdout.write(self.style.SUCCESS(f"Plans ready. {created} new plan(s) added."))
