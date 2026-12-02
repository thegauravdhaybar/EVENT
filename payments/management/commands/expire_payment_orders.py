"""
python manage.py expire_payment_orders

Unpaid Razorpay orders older than PAYMENT_ORDER_EXPIRY_HOURS become EXPIRED.
Run daily (Task Scheduler / cron) when you do not use Redis + Celery beat.
"""
from django.core.management.base import BaseCommand

from payments.services import expire_old_orders


class Command(BaseCommand):
    help = "Mark old unpaid payment orders as EXPIRED."

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(f"Expired {expire_old_orders()} order(s)."))
