"""
python manage.py expire_leads

Marks SENT / VIEWED leads past their expires_at as EXPIRED.
Run it every hour (cron / Task Scheduler). Celery beat also runs it hourly when REDIS_URL is set.
"""
from django.core.management.base import BaseCommand

from event_requests.services import expire_old_leads


class Command(BaseCommand):
    help = "Expire leads that suppliers did not answer in time."

    def handle(self, *args, **options):
        count = expire_old_leads()
        self.stdout.write(self.style.SUCCESS(f"Expired {count} lead(s)."))
