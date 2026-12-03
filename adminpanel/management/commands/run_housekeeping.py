"""
python manage.py run_housekeeping

Runs every time-based job once (lead expiry, plan expiry + reminders, payment
order expiry, closing requests after the event date, closing resolved tickets,
retrying failed email / push). See config/housekeeping.py.

Optional: the app already runs these by itself on normal API traffic
(HOUSEKEEPING_MINUTES). Use this from cron / Task Scheduler if you want them
on a fixed clock too. Safe to run any number of times.
"""
from django.core.management.base import BaseCommand

from config.housekeeping import run_all


class Command(BaseCommand):
    help = "Run all time-based jobs once (safe to repeat)."

    def handle(self, *args, **options):
        for name, result in run_all().items():
            self.stdout.write(f"{name}: {result}")
        self.stdout.write(self.style.SUCCESS("Housekeeping done."))
