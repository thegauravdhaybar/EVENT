from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounts.models import SupplierProfile
from events.models import Category, EventType
from listings.models import Listing
from locations.models import City, State
from subscriptions.models import SubscriptionPlan, SupplierSubscription

from .models import Connection, EventRequest, EventRequestItem, EventRequestItemSupplierPreference, Lead
from .services import (
    answer_lead,
    change_status,
    customer_decide_lead,
    expire_customer_decisions,
    expire_old_leads,
    set_item_preferences,
    submit_request,
)

User = get_user_model()


class SequentialSupplierWorkflowTests(TestCase):
    def setUp(self):
        self.state = State.objects.create(name="Maharashtra", code="MH", is_active=True)
        self.city = City.objects.create(name="Pune", state=self.state, is_active=True)
        self.event_type = EventType.objects.create(name="Wedding", is_active=True)
        self.cat_photo = Category.objects.create(name="Photography", is_active=True)
        self.cat_cater = Category.objects.create(name="Catering", is_active=True)

        self.customer = User.objects.create_user(
            email="customer@example.com", password="pass", role=User.Role.CUSTOMER
        )
        self.other_customer = User.objects.create_user(
            email="other@example.com", password="pass", role=User.Role.CUSTOMER
        )

        self.plan = SubscriptionPlan.objects.create(
            name="Pro", price=Decimal("1000.00"), duration_months=1, max_active_listings=10, is_active=True
        )

        self.photo_listings = [self._make_supplier_listing(f"Photo {i}", self.cat_photo, 10000 + i * 1000) for i in range(1, 4)]
        self.cater_listings = [self._make_supplier_listing(f"Cater {i}", self.cat_cater, 20000 + i * 1000) for i in range(1, 3)]

        self.event_request = EventRequest.objects.create(
            customer=self.customer,
            event_type=self.event_type,
            event_date=timezone.localdate() + timedelta(days=30),
            city=self.city,
            venue_pincode="411001",
            guest_count=100,
        )
        self.photo_item = EventRequestItem.objects.create(request=self.event_request, category=self.cat_photo, quantity=1)
        self.cater_item = EventRequestItem.objects.create(request=self.event_request, category=self.cat_cater, quantity=1)

        set_item_preferences(self.photo_item, [l.pk for l in self.photo_listings], customer=self.customer)
        set_item_preferences(self.cater_item, [l.pk for l in self.cater_listings], customer=self.customer)

    def _make_supplier_listing(self, name, category, price):
        user = User.objects.create_user(
            email=f"{name.lower().replace(' ', '_')}@example.com", password="pass", role=User.Role.SUPPLIER
        )
        supplier = SupplierProfile.objects.create(
            user=user, business_name=name, owner_name=name, city=self.city,
            approval_status=SupplierProfile.ApprovalStatus.APPROVED,
        )
        SupplierSubscription.objects.create(
            supplier=supplier,
            plan=self.plan,
            starts_at=timezone.now() - timedelta(days=1),
            expires_at=timezone.now() + timedelta(days=29),
            max_active_listings=10,
            status=SupplierSubscription.Status.ACTIVE,
        )
        listing = Listing.objects.create(
            supplier=supplier,
            category=category,
            title=f"{name} Package",
            price=Decimal(str(price)),
            status=Listing.Status.APPROVED,
        )
        listing.cities.add(self.city)
        return listing

    def test_submit_requires_acknowledgement_and_contacts_only_first_supplier(self):
        with self.assertRaises(ValidationError):
            submit_request(self.event_request, self.customer, acknowledge_sequential=False)

        submit_request(self.event_request, self.customer, acknowledge_sequential=True)
        self.event_request.refresh_from_db()
        self.assertTrue(self.event_request.sequential_acknowledged)
        self.assertEqual(self.event_request.status, EventRequest.Status.SUPPLIERS_CONTACTED)

        photo_leads = list(Lead.objects.filter(request_item=self.photo_item))
        self.assertEqual(len(photo_leads), 1)
        self.assertEqual(photo_leads[0].listing_id, self.photo_listings[0].pk)

        cater_leads = list(Lead.objects.filter(request_item=self.cater_item))
        self.assertEqual(len(cater_leads), 1)
        self.assertEqual(cater_leads[0].listing_id, self.cater_listings[0].pk)

    def test_supplier_decline_advances_to_next_supplier(self):
        submit_request(self.event_request, self.customer, acknowledge_sequential=True)
        lead1 = Lead.objects.get(request_item=self.photo_item, listing=self.photo_listings[0])

        answer_lead(lead1, new_status=Lead.Status.DECLINED, decline_reason="Booked")
        lead1.refresh_from_db()
        self.assertEqual(lead1.status, Lead.Status.DECLINED)

        leads = list(Lead.objects.filter(request_item=self.photo_item).order_by("id"))
        self.assertEqual(len(leads), 2)
        self.assertEqual(leads[1].listing_id, self.photo_listings[1].pk)

    def test_supplier_accept_and_quote_wait_for_customer_decision(self):
        submit_request(self.event_request, self.customer, acknowledge_sequential=True)
        lead1 = Lead.objects.get(request_item=self.photo_item, listing=self.photo_listings[0])

        answer_lead(lead1, new_status=Lead.Status.QUOTED, quoted_price=Decimal("12500.00"), message="Can do")
        lead1.refresh_from_db()
        self.photo_item.refresh_from_db()
        self.assertEqual(lead1.status, Lead.Status.QUOTED)
        self.assertEqual(lead1.customer_decision_status, Lead.CustomerDecisionStatus.PENDING)
        self.assertEqual(self.photo_item.selection_status, EventRequestItem.SelectionStatus.WAITING_CUSTOMER)
        self.assertFalse(Connection.objects.filter(request_item=self.photo_item).exists())

        # Unauthorized customer cannot decide
        with self.assertRaises(ValidationError):
            customer_decide_lead(lead1, customer=self.other_customer, decision="ACCEPT")

        # Customer accepts -> creates Connection, confirms item, but NOT whole request yet
        conn = customer_decide_lead(lead1, customer=self.customer, decision="ACCEPT")
        self.assertIsNotNone(conn)
        self.assertEqual(conn.agreed_price, Decimal("12500.00"))
        self.photo_item.refresh_from_db()
        self.event_request.refresh_from_db()
        self.assertEqual(self.photo_item.selection_status, EventRequestItem.SelectionStatus.CONFIRMED)
        self.assertEqual(self.event_request.status, EventRequest.Status.SUPPLIERS_CONTACTED)

        # Now confirm catering item -> whole request becomes CONFIRMED
        cater_lead = Lead.objects.get(request_item=self.cater_item)
        answer_lead(cater_lead, new_status=Lead.Status.ACCEPTED)
        customer_decide_lead(cater_lead, customer=self.customer, decision="ACCEPT")
        self.event_request.refresh_from_db()
        self.assertEqual(self.event_request.status, EventRequest.Status.CONFIRMED)

    def test_customer_reject_advances_to_next_supplier(self):
        submit_request(self.event_request, self.customer, acknowledge_sequential=True)
        lead1 = Lead.objects.get(request_item=self.photo_item, listing=self.photo_listings[0])
        answer_lead(lead1, new_status=Lead.Status.QUOTED, quoted_price=Decimal("50000.00"))

        customer_decide_lead(lead1, customer=self.customer, decision="REJECT", reason="Too expensive")
        lead1.refresh_from_db()
        self.assertEqual(lead1.customer_decision_status, Lead.CustomerDecisionStatus.REJECTED)
        self.assertFalse(Connection.objects.filter(request_item=self.photo_item).exists())

        leads = list(Lead.objects.filter(request_item=self.photo_item).order_by("id"))
        self.assertEqual(len(leads), 2)
        self.assertEqual(leads[1].listing_id, self.photo_listings[1].pk)

    def test_supplier_and_customer_expiry_are_idempotent(self):
        submit_request(self.event_request, self.customer, acknowledge_sequential=True)
        lead1 = Lead.objects.get(request_item=self.photo_item, listing=self.photo_listings[0])
        lead1.expires_at = timezone.now() - timedelta(hours=1)
        lead1.save(update_fields=["expires_at"])

        self.assertEqual(expire_old_leads(), 1)
        self.assertEqual(expire_old_leads(), 0)  # idempotent
        lead2 = Lead.objects.get(request_item=self.photo_item, listing=self.photo_listings[1])

        answer_lead(lead2, new_status=Lead.Status.ACCEPTED)
        lead2.customer_decision_deadline = timezone.now() - timedelta(hours=1)
        lead2.save(update_fields=["customer_decision_deadline"])

        self.assertEqual(expire_customer_decisions(), 1)
        self.assertEqual(expire_customer_decisions(), 0)  # idempotent
        self.assertTrue(Lead.objects.filter(request_item=self.photo_item, listing=self.photo_listings[2]).exists())

    def test_exhausted_when_all_suppliers_decline(self):
        submit_request(self.event_request, self.customer, acknowledge_sequential=True)
        for listing in self.cater_listings:
            lead = Lead.objects.get(request_item=self.cater_item, listing=listing)
            answer_lead(lead, new_status=Lead.Status.DECLINED, decline_reason="Busy")

        self.cater_item.refresh_from_db()
        self.assertEqual(self.cater_item.selection_status, EventRequestItem.SelectionStatus.EXHAUSTED)

    def test_cancelled_request_stops_progression(self):
        submit_request(self.event_request, self.customer, acknowledge_sequential=True)
        change_status(self.event_request, EventRequest.Status.CANCELLED, user=self.customer, note="Changed plans")
        lead1 = Lead.objects.get(request_item=self.photo_item, listing=self.photo_listings[0])
        lead1.refresh_from_db()
        self.assertEqual(lead1.status, Lead.Status.CANCELLED)
        with self.assertRaises(ValidationError):
            answer_lead(lead1, new_status=Lead.Status.ACCEPTED)
