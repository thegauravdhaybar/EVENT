"""Admin panel URLs. Mounted under /api/v1/ in config/urls.py."""
from django.urls import path

from . import views

urlpatterns = [
    # ---- #A admin ----------------------------------------------------------
    path("admin/audit-logs/search/", views.AuditLogSearchAPIView.as_view(), name="admin-audit-log-search"),
    path("admin/dashboard/", views.DashboardAPIView.as_view()),
    path("admin/reports/revenue/", views.RevenueReportAPIView.as_view()),
    path("admin/reports/requests/", views.RequestsReportAPIView.as_view()),
    path("admin/reports/suppliers/", views.SupplierReportAPIView.as_view()),
    path("admin/reports/reviews/", views.ReviewsReportAPIView.as_view()),
    path("admin/reports/support/", views.SupportReportAPIView.as_view()),
    path("admin/reports/list/", views.ReportListAPIView.as_view()),
    path("admin/exports/users/", views.UsersExportAPIView.as_view()),
    path("admin/exports/suppliers/", views.SuppliersExportAPIView.as_view()),
    path("admin/exports/payments/", views.PaymentsExportAPIView.as_view()),
    path("admin/exports/requests/", views.RequestsExportAPIView.as_view()),
    path("admin/exports/audit-logs/", views.AuditLogsExportAPIView.as_view()),
]
