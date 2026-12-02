"""
Celery app.

With REDIS_URL empty (default) tasks run immediately in the same process, so
no Redis or worker is needed. With REDIS_URL set, start:

    celery -A config worker -l info          (add --pool=solo on Windows)
    celery -A config beat -l info            (scheduled jobs)
"""
import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("config")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
