"""
Django settings for the EVENT backend.

Every value that changes between your laptop, staging and production is read
from environment variables (or from the .env file next to manage.py).
See .env.example for the full list with an explanation of each variable.
"""
import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

from corsheaders.defaults import default_headers

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    """Read "true"/"false" style environment variables."""
    value = os.getenv(name, "").strip()
    if not value:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def env_int(name, default):
    value = os.getenv(name, "").strip()
    return int(value) if value else default


def env_list(name, default=""):
    """Read comma separated environment variables into a list."""
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


# ---------------------------------------------------------------------------
# Core
# ---------------------------------------------------------------------------

SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
DEBUG = env_bool("DJANGO_DEBUG", False)

# Refuse to start in production with the example key or a short one.
if not DEBUG and (len(SECRET_KEY) < 50 or SECRET_KEY.startswith(("change-me", "django-insecure-"))):
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY is too weak for DJANGO_DEBUG=false. Generate one with: "
        'python -c "import secrets; print(secrets.token_urlsafe(50))"'
    )
# ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
ALLOWED_HOSTS = ['*']
CORS_ALLOW_ALL_ORIGINS = True


CORS_ALLOW_HEADERS = (*default_headers, "ngrok-skip-browser-warning")

# The Django admin website is NOT used. The admin panel is a separate frontend
# that calls the #A APIs. createsuperuser still works (it comes from auth).
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.staticfiles",
    # Third party
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "drf_spectacular",
    # Project apps
    "accounts",
    "events",
    "locations",
    "adminpanel",
    "subscriptions",
    "listings",
    "event_requests",
    "payments",
    "notifications",
    "reviews",
    "support",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Time-based jobs without a worker (config/housekeeping.py).
    "config.housekeeping.HousekeepingMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

AUTH_USER_MODEL = "accounts.User"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# ---------------------------------------------------------------------------
# Database (MySQL 8, utf8mb4)
# ---------------------------------------------------------------------------

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": os.environ["DB_NAME"],
        "USER": os.environ["DB_USER"],
        "PASSWORD": os.environ["DB_PASSWORD"],
        "HOST": os.getenv("DB_HOST", "127.0.0.1"),
        "PORT": os.getenv("DB_PORT", "3306"),
        "CONN_MAX_AGE": env_int("DB_CONN_MAX_AGE", 60),
        "OPTIONS": {
            "charset": "utf8mb4",
            "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
        },
        "TEST": {
            "CHARSET": "utf8mb4",
            "COLLATION": "utf8mb4_unicode_ci",
        },
    }
}


# ---------------------------------------------------------------------------
# Cache (used by throttling). Redis in production, memory on a laptop.
# ---------------------------------------------------------------------------

REDIS_URL = os.getenv("REDIS_URL", "")

if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        }
    }


# ---------------------------------------------------------------------------
# Passwords
# ---------------------------------------------------------------------------

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# ---------------------------------------------------------------------------
# Time and language (MySQL DATETIME has no time zone, Django handles it)
# ---------------------------------------------------------------------------

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True


# ---------------------------------------------------------------------------
# Static files
# ---------------------------------------------------------------------------

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"


# ---------------------------------------------------------------------------
# Django REST Framework
# ---------------------------------------------------------------------------

REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "config.schema.ProjectAutoSchema",
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    # Every API needs a logged in user unless the view says otherwise.
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_PARSER_CLASSES": [
        "rest_framework.parsers.JSONParser",
        "rest_framework.parsers.MultiPartParser",
        "rest_framework.parsers.FormParser",
    ],
    "EXCEPTION_HANDLER": "common.exceptions.api_exception_handler",
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
        # Extra, stricter limit for views that set `throttle_scope`.
        "rest_framework.throttling.ScopedRateThrottle",
    ],
    # Rates use the format "<number>/<second|minute|hour|day>".
    "DEFAULT_THROTTLE_RATES": {
        "anon": os.getenv("THROTTLE_ANON", "60/minute"),
        "user": os.getenv("THROTTLE_USER", "240/minute"),
        "auth_login": os.getenv("THROTTLE_LOGIN", "10/minute"),
        "auth_refresh": os.getenv("THROTTLE_REFRESH", "30/minute"),
        "auth_register": os.getenv("THROTTLE_REGISTER", "10/hour"),
        "auth_otp": os.getenv("THROTTLE_OTP", "5/minute"),
        "auth_password": os.getenv("THROTTLE_PASSWORD", "5/minute"),
        "payments": os.getenv("THROTTLE_PAYMENTS", "20/minute"),
        "exports": os.getenv("THROTTLE_EXPORTS", "10/minute"),
        "support": os.getenv("THROTTLE_SUPPORT", "20/hour"),
        "uploads": os.getenv("THROTTLE_UPLOADS", "20/minute"),
    },
    "NUM_PROXIES": env_int("DJANGO_NUM_PROXIES", 0),
}

# Default and maximum page sizes for list APIs (see common/pagination.py).
API_PAGE_SIZE = env_int("API_PAGE_SIZE", 20)
API_MAX_PAGE_SIZE = env_int("API_MAX_PAGE_SIZE", 100)


# ---------------------------------------------------------------------------
# JWT login tokens
# ---------------------------------------------------------------------------

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env_int("JWT_ACCESS_MINUTES", 15)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env_int("JWT_REFRESH_DAYS", 7)),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "SIGNING_KEY": os.getenv("JWT_SIGNING_KEY") or SECRET_KEY,
    "AUTH_HEADER_TYPES": ("Bearer",),
}


# ---------------------------------------------------------------------------
# OTP (one time password)
# ---------------------------------------------------------------------------

OTP_LENGTH = env_int("OTP_LENGTH", 6)
OTP_EXPIRY_MINUTES = env_int("OTP_EXPIRY_MINUTES", 10)
OTP_MAX_ATTEMPTS = env_int("OTP_MAX_ATTEMPTS", 5)
OTP_RESEND_SECONDS = env_int("OTP_RESEND_SECONDS", 60)
# Register flow: send OTP -> verify OTP -> register. The token from verify works this long.
REGISTER_TOKEN_MINUTES = env_int("REGISTER_TOKEN_MINUTES", 30)
# true: register needs the token from auth/register/otp/verify/ (email proven before the account exists).
REGISTER_OTP_REQUIRED = env_bool("REGISTER_OTP_REQUIRED", True)


# ---------------------------------------------------------------------------
# CORS (which websites may call this API from a browser)
# ---------------------------------------------------------------------------

CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS")
# true = any website may call the API ("*"). Fine while building the UI;
# set false in production and list your sites in CORS_ALLOWED_ORIGINS.
CORS_ALLOW_ALL_ORIGINS = env_bool("CORS_ALLOW_ALL_ORIGINS", False) or (
    DEBUG and env_bool("CORS_ALLOW_ALL_IN_DEBUG", True)
)


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------

DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "no-reply@example.com")

if os.getenv("EMAIL_MODE", "console") == "smtp":
    MAILERS = {
        "default": {
            "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
            "OPTIONS": {
                "host": os.getenv("EMAIL_HOST", "localhost"),
                "port": env_int("EMAIL_PORT", 587),
                "username": os.getenv("EMAIL_HOST_USER", ""),
                "password": os.getenv("EMAIL_HOST_PASSWORD", ""),
                "use_tls": env_bool("EMAIL_USE_TLS", True),
                "timeout": 10,
            },
        },
    }
else:
    # Prints emails (and OTP codes) in the runserver terminal.
    MAILERS = {
        "default": {
            "BACKEND": "django.core.mail.backends.console.EmailBackend",
        },
    }


# ---------------------------------------------------------------------------
# File storage
#
# Models use normal FileFields. Where the bytes go is decided here:
#   AWS_S3_BUCKET set   -> private S3 bucket (common/storage/s3.py)
#   AWS_S3_BUCKET empty -> local "media" folder (only for your laptop)
# ---------------------------------------------------------------------------

AWS_S3_BUCKET = os.getenv("AWS_S3_BUCKET", "")
AWS_S3_REGION = os.getenv("AWS_S3_REGION", "ap-south-1")
AWS_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID", "")
AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY", "")
AWS_S3_ENDPOINT_URL = os.getenv("AWS_S3_ENDPOINT_URL", "")
AWS_S3_URL_EXPIRY_SECONDS = env_int("AWS_S3_URL_EXPIRY_SECONDS", 300)

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

if AWS_S3_BUCKET:
    DEFAULT_FILE_STORAGE_BACKEND = {"BACKEND": "common.storage.s3.S3Storage"}
else:
    DEFAULT_FILE_STORAGE_BACKEND = {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"allow_overwrite": True},
    }

STORAGES = {
    "default": DEFAULT_FILE_STORAGE_BACKEND,
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

# Profile photo of any user (JPG, PNG, WEBP)
PROFILE_PHOTO_MAX_MB = env_int("PROFILE_PHOTO_MAX_MB", 2)

# Supplier KYC documents (PDF, JPG, PNG)
KYC_MAX_UPLOAD_MB = env_int("KYC_MAX_UPLOAD_MB", 5)
KYC_MAX_DOCUMENTS = env_int("KYC_MAX_DOCUMENTS", 10)

# Listing photos and videos (videos are MP4)
LISTING_IMAGE_MAX_MB = env_int("LISTING_IMAGE_MAX_MB", 5)
LISTING_VIDEO_MAX_MB = env_int("LISTING_VIDEO_MAX_MB", 50)
LISTING_MAX_IMAGES = env_int("LISTING_MAX_IMAGES", 10)
LISTING_MAX_VIDEOS = env_int("LISTING_MAX_VIDEOS", 2)

# Hours a supplier has to answer a lead before it expires.
LEAD_EXPIRY_HOURS = env_int("LEAD_EXPIRY_HOURS", 48)
# Hours a customer has to accept or reject a supplier's acceptance/quote before it expires.
CUSTOMER_DECISION_EXPIRY_HOURS = env_int("CUSTOMER_DECISION_EXPIRY_HOURS", 48)

# Django refuses request bodies bigger than this (bytes). Keep it a bit above
# the biggest file the API accepts through the server.
DATA_UPLOAD_MAX_MEMORY_SIZE = env_int("DATA_UPLOAD_MAX_MEMORY_SIZE", 10 * 1024 * 1024)
FILE_UPLOAD_MAX_MEMORY_SIZE = DATA_UPLOAD_MAX_MEMORY_SIZE


# ---------------------------------------------------------------------------
# API docs (Swagger UI at /api/docs/, OpenAPI file at /api/schema/)
# On by default only when DEBUG is on. In production keep it off, or turn it
# on for staging only.
# ---------------------------------------------------------------------------

API_DOCS_ENABLED = env_bool("API_DOCS_ENABLED", DEBUG)

SPECTACULAR_SETTINGS = {
    "TITLE": "EVENT API",
    "DESCRIPTION": (
        "Event marketplace backend. #A = admin panel, #S = supplier app, #C = customer app. "
        "Ids are never in URLs: send them in the JSON body. Log in with POST /api/v1/auth/login/, "
        "then press Authorize and paste the access token."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "SCHEMA_PATH_PREFIX": "/api/v1",
    "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny"],
    "SERVE_AUTHENTICATION": [],
    "SORT_OPERATIONS": False,
    # Several models have a "status" field; give each list its own name in the docs.
    "ENUM_NAME_OVERRIDES": {
        "EventRequestStatusEnum": "event_requests.models.EventRequest.Status",
        "LeadStatusEnum": "event_requests.models.Lead.Status",
        "PaymentStatusEnum": "payments.models.PaymentOrder.Status",
        "ListingStatusEnum": "listings.models.Listing.Status",
        "SupplierStatusEnum": "accounts.models.SupplierProfile.ApprovalStatus",
        "SubscriptionStatusEnum": "subscriptions.models.SupplierSubscription.Status",
        "TicketStatusEnum": "support.models.Ticket.Status",
        "TicketSearchStatusEnum": [
            "OPEN", "IN_PROGRESS", "WAITING_FOR_USER", "RESOLVED", "CLOSED", "OPEN_ANY",
        ],
        "TicketReplyStatusEnum": ["IN_PROGRESS", "WAITING_FOR_USER", "RESOLVED"],
    },
}


# ---------------------------------------------------------------------------
# Background jobs (Celery) - OPTIONAL
#
# Since batch 6 nothing depends on a worker: email / push are sent straight away
# and time-based jobs run through config/housekeeping.py. Celery beat can still
# run the old scheduled tasks if you start it; they are safe to run alongside.
# ---------------------------------------------------------------------------

from celery.schedules import crontab  # noqa: E402

CELERY_BROKER_URL = REDIS_URL or "memory://"
CELERY_TASK_ALWAYS_EAGER = not REDIS_URL
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_TASK_IGNORE_RESULT = True
CELERY_TIMEZONE = TIME_ZONE
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_BEAT_SCHEDULE = {
    "expire-leads-hourly": {
        "task": "event_requests.tasks.expire_leads_task",
        "schedule": crontab(minute=5),
    },
    "expire-subscriptions-daily": {
        "task": "subscriptions.tasks.expire_subscriptions_task",
        "schedule": crontab(hour=0, minute=10),
    },
    "subscription-reminders-daily": {
        "task": "subscriptions.tasks.send_subscription_reminders_task",
        "schedule": crontab(hour=9, minute=0),
    },
    "expire-payment-orders-daily": {
        "task": "payments.tasks.expire_old_orders_task",
        "schedule": crontab(hour=1, minute=0),
    },
}

# Days before the plan ends when the supplier gets a reminder.
SUBSCRIPTION_REMINDER_DAYS = [int(day) for day in env_list("SUBSCRIPTION_REMINDER_DAYS", "7,3,1")]


# ---------------------------------------------------------------------------
# Payments (Razorpay)
# ---------------------------------------------------------------------------

RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID", "")
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET", "")
RAZORPAY_WEBHOOK_SECRET = os.getenv("RAZORPAY_WEBHOOK_SECRET", "")
RAZORPAYX_KEY_ID = os.getenv("RAZORPAYX_KEY_ID", "")
RAZORPAYX_KEY_SECRET = os.getenv("RAZORPAYX_KEY_SECRET", "")
RAZORPAYX_ACCOUNT_NUMBER = os.getenv("RAZORPAYX_ACCOUNT_NUMBER", "")
PAYMENT_CURRENCY = "INR"
# Unpaid orders older than this are marked EXPIRED by the daily job.
PAYMENT_ORDER_EXPIRY_HOURS = env_int("PAYMENT_ORDER_EXPIRY_HOURS", 24)

# Printed on invoices.
INVOICE_COMPANY_NAME = os.getenv("INVOICE_COMPANY_NAME", "Event Marketplace")
INVOICE_COMPANY_ADDRESS = os.getenv("INVOICE_COMPANY_ADDRESS", "")
INVOICE_GSTIN = os.getenv("INVOICE_GSTIN", "")


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------

# false = only in-app notifications, no emails.
NOTIFICATION_EMAILS = env_bool("NOTIFICATION_EMAILS", True)
# Firebase service account JSON file for push (Android, iOS, web). Empty = push turned off.
FCM_CREDENTIALS_FILE = os.getenv("FCM_CREDENTIALS_FILE", "")


# ---------------------------------------------------------------------------
# Housekeeping (no worker needed, see config/housekeeping.py)
# ---------------------------------------------------------------------------

# Run the time-based jobs at most once every N minutes, on a normal API request. 0 = off
# (then use `python manage.py run_housekeeping` from cron, or Celery beat).
HOUSEKEEPING_MINUTES = env_int("HOUSEKEEPING_MINUTES", 10)


# ---------------------------------------------------------------------------
# Reviews and support tickets
# ---------------------------------------------------------------------------

# A customer can review a supplier for this many days after the request is COMPLETED.
REVIEW_WINDOW_DAYS = env_int("REVIEW_WINDOW_DAYS", 60)
# true = venue / profile pincodes must exist in the pincode master. false = any valid
# 6-digit pincode (a known pincode must still match the chosen city).
PINCODE_STRICT = env_bool("PINCODE_STRICT", False)
# Support ticket attachments (PDF, JPG, PNG, WEBP).
SUPPORT_ATTACHMENT_MAX_MB = env_int("SUPPORT_ATTACHMENT_MAX_MB", 5)
# RESOLVED tickets with no new message for this many days become CLOSED.
SUPPORT_AUTO_CLOSE_DAYS = env_int("SUPPORT_AUTO_CLOSE_DAYS", 7)


# ---------------------------------------------------------------------------
# Security headers (turned on automatically when DEBUG is off)
# ---------------------------------------------------------------------------

SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = "same-origin"

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", True)
    SECURE_HSTS_SECONDS = env_int("DJANGO_HSTS_SECONDS", 3600)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("DJANGO_HSTS_INCLUDE_SUBDOMAINS", False)
    SECURE_HSTS_PRELOAD = env_bool("DJANGO_HSTS_PRELOAD", False)

# This API uses only JWT in the Authorization header (no cookies, no sessions),
# so CSRF protection does not apply. HSTS subdomains / preload are opt-in above.
SILENCED_SYSTEM_CHECKS = ["security.W003", "security.W005", "security.W021"]


# ---------------------------------------------------------------------------
# Logging (prints to the console; your server collects it)
# ---------------------------------------------------------------------------

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "simple": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "simple"},
    },
    "root": {"handlers": ["console"], "level": os.getenv("LOG_LEVEL", "INFO")},
}
