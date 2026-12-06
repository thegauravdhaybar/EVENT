"""
Demo data for local testing (NOT for the live server).

    python manage.py seed_demo            add the demo data (once; run again = nothing new)
    python manage.py seed_demo --clear    remove ALL demo data (only @demo.com users and their data)
    python manage.py seed_demo --reset    remove, then add again (fresh dates)

All demo logins use the password  Demo@12345 :
    admin@demo.com
    supplier1@demo.com ... supplier5@demo.com
    customer1@demo.com ... customer5@demo.com

Existing users and data are never touched. Ids are never hard-coded: new rows
simply get the next free ids (e.g. users from 4 if you already have 3).
No files or images are created (photos, KYC, listing media stay empty).
Refuses to run when DJANGO_DEBUG=false.
"""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import CustomerProfile, SupplierProfile, User
from event_requests.models import Connection, EventRequest, Lead, RequestNote, RequestStatusHistory
from events.models import Category, EventType
from locations.models import City
from listings.models import Listing
from notifications.models import Notification
from payments.models import PaymentOrder
from reviews.models import Review
from subscriptions.models import SubscriptionPlan, SupplierSubscription
from subscriptions.services import activate_subscription
from support.models import Ticket, TicketMessage

DOMAIN = "@demo.com"
PASSWORD = "Demo@12345"
Status = EventRequest.Status

# email no., business, owner, city, pincode, approval, listings [(category, title, price, unit)]
SUPPLIERS = [
    (1, "Shree Photo Studio", "Rahul Patil", "Pune", "411001", "APPROVED", [
        ("Photography", "Wedding Photography - Candid + Traditional", "45000", "PER_EVENT"),
        ("Videography", "Cinematic Wedding Film", "60000", "PER_EVENT"),
    ]),
    (2, "Sur Sangam Band", "Imran Shaikh", "Mumbai", "400001", "APPROVED", [
        ("Band", "Baraat Band (20 members)", "35000", "PER_EVENT"),
        ("DJ", "DJ with Sound and Lights", "18000", "PER_EVENT"),
    ]),
    (3, "Annapurna Caterers", "Sunita Deshmukh", "Nagpur", "440001", "APPROVED", [
        ("Catering", "Veg Thali - Maharashtrian", "450", "PER_PLATE"),
        ("Catering", "Veg + Non-Veg Buffet", "750", "PER_PLATE"),
    ]),
    (4, "Rangoli Decorators", "Amit Kulkarni", "Nashik", "422001", "APPROVED", [
        ("Decoration", "Stage and Mandap Decoration", "55000", "PER_PACKAGE"),
        ("Lighting", "Fairy and Floral Lighting", "15000", "PER_EVENT"),
    ]),
    (5, "Glow Makeup Artistry", "Neha Joshi", "Thane", "400601", "PENDING", [
        ("Makeup", "Bridal Makeup (HD)", "25000", "PER_PACKAGE"),
    ]),
]

# email no., full name, city, pincode
CUSTOMERS = [
    (1, "Priya Shah", "Pune", "411001"),
    (2, "Rohan Mehta", "Mumbai", "400001"),
    (3, "Sneha Kulkarni", "Pune", "411001"),
    (4, "Vikram Singh", "Nagpur", "440001"),
    (5, "Anjali Rao", "Nashik", "422001"),
]


class Command(BaseCommand):
    help = "Add demo users and data for local testing (password Demo@12345). --clear removes it."

    def add_arguments(self, parser):
        parser.add_argument("--clear", action="store_true", help="Remove all demo data and stop.")
        parser.add_argument("--reset", action="store_true", help="Remove all demo data, then add it again.")

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_demo only runs with DJANGO_DEBUG=true (never on the live server).")

        if options["clear"] or options["reset"]:
            removed = clear_demo()
            self.stdout.write(self.style.SUCCESS(f"Demo data removed ({removed} demo users)."))
            if options["clear"]:
                return

        if User.objects.filter(email=f"admin{DOMAIN}").exists():
            self.stdout.write("Demo data is already there. Use --reset for a fresh copy.")
            self.print_logins()
            return

        call_command("seed_catalog", stdout=self.stdout)
        call_command("seed_plans", stdout=self.stdout)
        with transaction.atomic():
            counts = build_demo()
        self.stdout.write(self.style.SUCCESS(
            "Demo data added: " + ", ".join(f"{value} {name}" for name, value in counts.items())
        ))
        self.print_logins()

    def print_logins(self):
        self.stdout.write(f"\nLogins (password for all: {PASSWORD})")
        self.stdout.write(f"  admin       admin{DOMAIN}")
        for number, business, *_ in SUPPLIERS:
            self.stdout.write(f"  supplier    supplier{number}{DOMAIN:<12} {business}")
        for number, name, *_ in CUSTOMERS:
            self.stdout.write(f"  customer    customer{number}{DOMAIN:<12} {name}")


# ---------------------------------------------------------------------------
# Remove
# ---------------------------------------------------------------------------

def clear_demo():
    """Delete every @demo.com user and everything that belongs to them."""
    with transaction.atomic():
        users = User.objects.filter(email__iendswith=DOMAIN)
        suppliers = SupplierProfile.objects.filter(user__in=users)
        # PROTECT links first (payment orders keep a supplier), then the users cascade the rest.
        PaymentOrder.objects.filter(supplier__in=suppliers).delete()
        count = users.count()
        users.delete()
    return count


# ---------------------------------------------------------------------------
# Add
# ---------------------------------------------------------------------------

def city(name):
    found = City.objects.filter(name__iexact=name, state__code="MH").first()
    if found is None:
        raise CommandError(f"City {name} not found. Run python manage.py seed_catalog first.")
    return found


def build_demo():
    now = timezone.now()
    today = timezone.localdate()
    categories = {category.name: category for category in Category.objects.all()}
    event_types = {event_type.name: event_type for event_type in EventType.objects.all()}
    plan = SubscriptionPlan.objects.filter(duration_months=3).order_by("price").first() or SubscriptionPlan.objects.first()
    counts = {"users": 0, "listings": 0, "requests": 0, "leads": 0, "connections": 0, "reviews": 0, "tickets": 0}

    admin = User.objects.create_superuser(
        email=f"admin{DOMAIN}", password=PASSWORD, first_name="Demo", last_name="Admin", phone="+919800000000"
    )
    counts["users"] += 1

    # ---- suppliers, plans, listings ---------------------------------------
    suppliers, listings = {}, {}
    for number, business, owner, city_name, pincode, approval, items in SUPPLIERS:
        user = User.objects.create_user(
            email=f"supplier{number}{DOMAIN}", password=PASSWORD, role=User.Role.SUPPLIER,
            phone=f"+91981000000{number}", first_name=owner.split()[0], last_name=owner.split()[-1], is_verified=True,
        )
        counts["users"] += 1
        profile = SupplierProfile.objects.create(
            user=user, business_name=business, owner_name=owner, city=city(city_name), pincode=pincode,
            address=f"Shop {number}, Main Road, {city_name}", about=f"{business}: trusted for 10+ years in {city_name}.",
            approval_status=approval,
            reviewed_at=now if approval == "APPROVED" else None, reviewed_by=admin if approval == "APPROVED" else None,
        )
        suppliers[number] = profile
        if approval == "APPROVED" and plan is not None:
            activate_subscription(
                supplier=profile, plan=plan, source=SupplierSubscription.Source.MANUAL,
                created_by=admin, note="Demo data",
            )
        served = [city(city_name), city("Pune"), city("Mumbai")]
        for index, (category, title, price, unit) in enumerate(items):
            approved = approval == "APPROVED"
            listing = Listing.objects.create(
                supplier=profile, category=categories[category], title=title, price=Decimal(price), price_unit=unit,
                description=f"{title} by {business}. Packages can be customised.",
                status=Listing.Status.APPROVED if approved else Listing.Status.PENDING_APPROVAL,
                submitted_at=now, reviewed_at=now if approved else None, reviewed_by=admin if approved else None,
            )
            listing.cities.set(set(served))
            listing.event_types.set([event_types[name] for name in ("Marriage", "Engagement", "Birthday")
                                     if name in event_types])
            listings[(number, index)] = listing
            counts["listings"] += 1

    # ---- customers -----------------------------------------------------------
    customers = {}
    for number, full_name, city_name, pincode in CUSTOMERS:
        user = User.objects.create_user(
            email=f"customer{number}{DOMAIN}", password=PASSWORD, role=User.Role.CUSTOMER,
            phone=f"+91982000000{number}", first_name=full_name.split()[0], last_name=full_name.split()[-1],
            is_verified=True,
        )
        CustomerProfile.objects.create(
            user=user, full_name=full_name, city=city(city_name), pincode=pincode,
            address=f"Flat {number}0{number}, Green Park Society, {city_name}",
        )
        customers[number] = user
        counts["users"] += 1

    def history(event_request, to_status, note, by=None):
        RequestStatusHistory.objects.create(
            request=event_request, from_status="", to_status=to_status, note=note, changed_by=by,
        )

    def new_request(customer, status, days, city_name, event_type, items, **extra):
        event_request = EventRequest.objects.create(
            customer=customer, event_type=event_types[event_type], event_date=today + timedelta(days=days),
            city=city(city_name), status=status, venue=extra.pop("venue", "Royal Banquet Hall"),
            venue_address=f"Plot 12, Station Road, {city_name}", landmark="Opposite City Mall",
            venue_pincode=extra.pop("pincode", "411001"), guest_count=extra.pop("guests", 300),
            budget=Decimal(extra.pop("budget", "300000")), notes=extra.pop("notes", ""),
            submitted_at=None if status == Status.DRAFT else now - timedelta(days=2), **extra,
        )
        created = [event_request.items.create(category=categories[name], preferred_listing=listing, notes="")
                   for name, listing in items]
        history(event_request, status, "Demo data")
        counts["requests"] += 1
        return event_request, created

    def lead(item, supplier_no, listing, status, quoted=None):
        counts["leads"] += 1
        answered = status in (Lead.Status.ACCEPTED, Lead.Status.QUOTED, Lead.Status.DECLINED)
        return Lead.objects.create(
            request_item=item, supplier=suppliers[supplier_no], listing=listing, status=status,
            admin_message="Customer is looking for a good package, please share your best price.",
            supplier_message="Available on this date." if answered else "",
            quoted_price=Decimal(quoted) if quoted else None, sent_by=admin,
            expires_at=now + timedelta(days=3), viewed_at=now if status != Lead.Status.SENT else None,
            responded_at=now if answered else None,
        )

    def connect(event_request, item, lead_row, price, done=False):
        counts["connections"] += 1
        return Connection.objects.create(
            request=event_request, request_item=item, supplier=lead_row.supplier, lead=lead_row,
            agreed_price=Decimal(price), platform_fee=Decimal("1000"), connected_by=admin,
            job_done_at=now - timedelta(days=1) if done else None,
        )

    photo, band, food = listings[(1, 0)], listings[(2, 0)], listings[(3, 0)]

    # customer1: a DRAFT and a CANCELLED request
    new_request(customers[1], Status.DRAFT, 60, "Pune", "Birthday", [("Photography", photo)], guests=80,
                budget="60000")
    cancelled, _ = new_request(customers[1], Status.CANCELLED, 25, "Pune", "Engagement", [("Band", None)],
                               cancelled_at=now - timedelta(days=1), cancel_reason="Event postponed.")
    history(cancelled, Status.CANCELLED, "Event postponed.")

    # customer2: SUBMITTED, waiting for admin
    submitted, _ = new_request(customers[2], Status.SUBMITTED, 45, "Mumbai", "Marriage",
                               [("Band", band), ("Catering", None)], pincode="400001", guests=500, budget="800000")

    # customer3: SUPPLIERS_CONTACTED with leads (one quoted, one waiting)
    contacted, items = new_request(customers[3], Status.SUPPLIERS_CONTACTED, 30, "Pune", "Marriage",
                                   [("Photography", photo), ("Band", None)], first_response_at=now - timedelta(days=1),
                                   assigned_to=admin)
    lead(items[0], 1, photo, Lead.Status.QUOTED, "42000")
    lead(items[1], 2, band, Lead.Status.SENT)
    RequestNote.objects.create(request=contacted, author=admin, text="Customer prefers candid photography.")

    # customer4: CONFIRMED (connected, event still ahead)
    confirmed, items = new_request(customers[4], Status.CONFIRMED, 15, "Nagpur", "Marriage",
                                   [("Catering", food)], pincode="440001", guests=400,
                                   first_response_at=now - timedelta(days=5), confirmed_at=now - timedelta(days=2))
    connect(confirmed, items[0], lead(items[0], 3, food, Lead.Status.ACCEPTED), "180000")

    # customer5: COMPLETED (event 10 days ago) with a review, and a second one still to review
    completed, items = new_request(customers[5], Status.COMPLETED, -10, "Pune", "Marriage",
                                   [("Photography", photo), ("Band", band)],
                                   first_response_at=now - timedelta(days=20), confirmed_at=now - timedelta(days=15),
                                   completed_at=now - timedelta(days=9), review_requested_at=now - timedelta(days=9))
    photo_connection = connect(completed, items[0], lead(items[0], 1, photo, Lead.Status.QUOTED, "40000"),
                               "40000", done=True)
    connect(completed, items[1], lead(items[1], 2, band, Lead.Status.ACCEPTED), "32000", done=True)
    Review.objects.create(
        connection=photo_connection, request=completed, supplier=suppliers[1], customer=customers[5], listing=photo,
        rating=5, comment="Beautiful candid photos, delivered on time.", delivered=True,
        supplier_reply="Thank you! It was a pleasure.", replied_at=now - timedelta(days=3),
    )
    counts["reviews"] += 1

    # ---- help tickets --------------------------------------------------------
    open_ticket = Ticket.objects.create(
        user=customers[2], role="CUSTOMER", subject="When will I get supplier details?",
        category=Ticket.Category.REQUEST, request=submitted, last_message_at=now,
    )
    TicketMessage.objects.create(ticket=open_ticket, author=customers[2],
                                 text="I submitted my request 2 days ago. When will suppliers contact me?")
    answered = Ticket.objects.create(
        user=suppliers[1].user, role="SUPPLIER", subject="Payment done but plan not showing",
        category=Ticket.Category.PAYMENT, status=Ticket.Status.WAITING_FOR_USER, assigned_to=admin,
        first_staff_reply_at=now, last_message_at=now,
    )
    TicketMessage.objects.create(ticket=answered, author=suppliers[1].user, text="I paid for a plan but it is not active.")
    TicketMessage.objects.create(ticket=answered, author=admin, is_staff=True,
                                 text="Your plan is active now. Please check and confirm.")
    counts["tickets"] += 2

    # ---- a few bell notifications --------------------------------------------
    Notification.objects.bulk_create([
        Notification(user=customers[3], kind="lead.quoted", title="You have a new quote",
                     body="Shree Photo Studio sent a quote for your Marriage.", data={"request_id": contacted.pk}),
        Notification(user=suppliers[2].user, kind="lead.new", title="New lead",
                     body="Baraat Band needed in Pune.", data={"request_id": contacted.pk}),
    ])
    return counts
