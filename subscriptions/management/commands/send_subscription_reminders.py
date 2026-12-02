"""
python manage.py send_subscription_reminders

Reminds suppliers 7, 3 and 1 day(s) before their plan ends (SUBSCRIPTION_REMINDER_DAYS).
Each reminder is sent only once, so running it more often is safe. Run daily.
"""
from django.core.management.base import BaseCommand

from subscriptions.services import send_renewal_reminders


class Command(BaseCommand):
    help = "Send 'your plan ends soon' reminders."

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(f"Sent {send_renewal_reminders()} reminder(s)."))
