"""
Mark finished subscriptions as EXPIRED.

    python manage.py expire_subscriptions

Listings of expired suppliers are already hidden from customers by the browse
query (it checks the dates), so this command only keeps statuses tidy for
reports and tells suppliers their plan ended. Run it once a day: Windows Task
Scheduler or cron, or let Celery beat run it when REDIS_URL is set.
"""
from django.core.management.base import BaseCommand

from subscriptions.services import expire_finished_subscriptions


class Command(BaseCommand):
    help = "Mark subscriptions whose end date has passed as EXPIRED."

    def handle(self, *args, **options):
        count = expire_finished_subscriptions()
        self.stdout.write(self.style.SUCCESS(f"{count} subscription(s) marked EXPIRED."))
