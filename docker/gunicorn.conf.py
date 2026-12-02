"""Gunicorn settings (the web server that runs Django in production)."""
import multiprocessing
import os

bind = "0.0.0.0:8000"
# 2-4 workers per CPU is normal. WEB_CONCURRENCY in .env overrides it.
workers = int(os.getenv("WEB_CONCURRENCY", min(multiprocessing.cpu_count() * 2 + 1, 5)))
timeout = 60
graceful_timeout = 30
keepalive = 5
# Restart workers now and then so memory never grows for ever.
max_requests = 1000
max_requests_jitter = 100
accesslog = "-"
errorlog = "-"
forwarded_allow_ips = "*"
