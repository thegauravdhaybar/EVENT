from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import SupplierProfile
from events.models import Category, EventType, VenueType
from listings.models import Listing
from locations.models import City
from subscriptions.models import SubscriptionPlan, SupplierSubscription

User = get_user_model()


class Command(BaseCommand):
    help = "Seed sample business data (plans, venue types, approved suppliers, and approved listings)."

    def handle(self, *args, **options):
        plan, _ = SubscriptionPlan.objects.get_or_create(
            name="Pro Plan",
            defaults={
                "price": Decimal("1999.00"),
                "duration_months": 12,
                "max_active_listings": 20,
                "is_active": True,
            },
        )

        venue_types = [
            "Banquet Hall",
            "Lawn",
            "Hotel",
            "Resort",
            "Farmhouse",
            "Convention Center",
            "Community Hall",
            "Rooftop Terrace",
            "Heritage Palace",
            "Beachfront Venue",
            "Clubhouse",
            "Auditorium",
        ]
        for idx, vt_name in enumerate(venue_types, start=1):
            VenueType.objects.get_or_create(name=vt_name, defaults={"sort_order": idx, "is_active": True})

        city = City.objects.filter(is_active=True).first()
        if not city:
            self.stderr.write(self.style.ERROR("No cities found. Run load_india_locations first."))
            return

        categories = list(Category.objects.filter(is_active=True))
        event_types = list(EventType.objects.filter(is_active=True))
        if not categories:
            self.stderr.write(self.style.ERROR("No categories found. Run seed_catalog first."))
            return

        created_listings = 0
        for s_idx in range(1, 4):
            email = f"supplier{s_idx}@example.com"
            user, created = User.objects.get_or_create(
                email=email,
                defaults={"role": User.Role.SUPPLIER, "is_active": True},
            )
            if created:
                user.set_password("Supplier@123")
                user.save(update_fields=["password"])

            supplier, _ = SupplierProfile.objects.get_or_create(
                user=user,
                defaults={
                    "business_name": f"Sample Events Co {s_idx}",
                    "owner_name": f"Owner {s_idx}",
                    "city": city,
                    "approval_status": SupplierProfile.ApprovalStatus.APPROVED,
                },
            )

            if not SupplierSubscription.objects.filter(supplier=supplier, status=SupplierSubscription.Status.ACTIVE).exists():
                SupplierSubscription.objects.create(
                    supplier=supplier,
                    plan=plan,
                    starts_at=timezone.now() - timedelta(days=1),
                    expires_at=timezone.now() + timedelta(days=364),
                    max_active_listings=plan.max_active_listings,
                    status=SupplierSubscription.Status.ACTIVE,
                )

            for cat in categories:
                listing, l_created = Listing.objects.get_or_create(
                    supplier=supplier,
                    category=cat,
                    title=f"{cat.name} Package {s_idx}",
                    defaults={
                        "price": Decimal(str(10000 + s_idx * 2500)),
                        "status": Listing.Status.APPROVED,
                        "serves_all_cities": True,
                    },
                )
                if l_created:
                    listing.cities.add(city)
                    if event_types:
                        listing.event_types.set(event_types)
                    created_listings += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Sample business data ready. Created {created_listings} new approved listings (password: Supplier@123)."
            )
        )
