"""
Main URL file. Every app keeps its own urls.py; they are all under /api/v1/.

Rule for every API: ids are never in the URL. Send them in the JSON body.
"""
from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path

from config.views import HealthCheckAPIView

urlpatterns = [
    path("api/v1/health/", HealthCheckAPIView.as_view(), name="health"),
    path("api/v1/", include("accounts.urls")),
    path("api/v1/", include("events.urls")),
    path("api/v1/", include("locations.urls")),
    path("api/v1/", include("adminpanel.urls")),
    path("api/v1/", include("subscriptions.urls")),
    path("api/v1/", include("listings.urls")),
    path("api/v1/", include("event_requests.urls")),
    path("api/v1/", include("payments.urls")),
    path("api/v1/", include("notifications.urls")),
    path("api/v1/", include("reviews.urls")),
    path("api/v1/", include("support.urls")),
]

# Swagger UI and the OpenAPI file (API_DOCS_ENABLED, on by default with DEBUG).
if settings.API_DOCS_ENABLED:
    from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

    urlpatterns += [
        path("api/schema/", SpectacularAPIView.as_view(), name="api-schema"),
        path("api/docs/", SpectacularSwaggerView.as_view(url_name="api-schema"), name="api-docs"),
    ]

# Local files (only when S3 is not set up and DEBUG is on, i.e. on your laptop).
if settings.DEBUG and not settings.AWS_S3_BUCKET:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
