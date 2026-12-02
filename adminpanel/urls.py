"""Admin panel URLs. Mounted under /api/v1/ in config/urls.py."""
from django.urls import path

from . import views

urlpatterns = [
    # ---- #A admin ----------------------------------------------------------
    path("admin/audit-logs/search/", views.AuditLogSearchAPIView.as_view(), name="admin-audit-log-search"),
]
