"""
Admin panel APIs (admin only): audit log, dashboard, reports, CSV exports.
Every admin report and the dashboard live here (no other app has admin reports).

#A = admin
"""
import math

from rest_framework.response import Response
from rest_framework.views import APIView

from common.permissions import IsAdmin

from . import exports, reports
from .models import AuditLog
from .reports import in_date_range
from .serializers import (
    AuditLogSearchInputSerializer,
    AuditLogSerializer,
    DateRangeInputSerializer,
    ExportInputSerializer,
    RevenueReportInputSerializer,
    SupplierReportInputSerializer,
)
from .services import log_action


class AuditLogSearchAPIView(APIView):
    """#A  POST /api/v1/admin/audit-logs/search/  -> who did what, with filters."""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = AuditLogSearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data

        logs = AuditLog.objects.select_related("actor")
        if filters.get("action"):
            logs = logs.filter(action=filters["action"])
        if filters.get("target_type"):
            logs = logs.filter(target_type=filters["target_type"])
        if filters.get("target_id"):
            logs = logs.filter(target_id=filters["target_id"])
        if filters.get("actor_id"):
            logs = logs.filter(actor_id=filters["actor_id"])
        logs = in_date_range(logs, "created_at", filters.get("date_from"), filters.get("date_to"))

        page, page_size = filters["page"], filters["page_size"]
        total = logs.count()
        start = (page - 1) * page_size
        return Response({
            "count": total,
            "page": page,
            "page_size": page_size,
            "total_pages": math.ceil(total / page_size),
            "results": AuditLogSerializer(logs[start:start + page_size], many=True).data,
        })


# ===========================================================================
# Dashboard and reports  (#A)
# ===========================================================================

class DashboardAPIView(APIView):
    """#A  GET /api/v1/admin/dashboard/  -> to-do counts, users, listings, requests, revenue, tickets, reviews, trends."""

    permission_classes = [IsAdmin]

    def get(self, request):
        return Response(reports.dashboard())


class RevenueReportAPIView(APIView):
    """#A  POST /api/v1/admin/reports/revenue/  {"date_from", "date_to", "group_by": "day|month"}"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = RevenueReportInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(reports.revenue_report(**serializer.validated_data))


class RequestsReportAPIView(APIView):
    """#A  POST /api/v1/admin/reports/requests/  {"date_from", "date_to"}  (by submit date)"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = DateRangeInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        return Response(reports.requests_report(date_from=data.get("date_from"), date_to=data.get("date_to")))


class ReportListAPIView(APIView):
    """#A  GET /api/v1/admin/reports/list/  -> the reports the Reports page can show, with their filters."""

    permission_classes = [IsAdmin]

    def get(self, request):
        return Response({"results": reports.REPORTS})


class ReviewsReportAPIView(APIView):
    """#A  POST /api/v1/admin/reports/reviews/  {"date_from", "date_to"}  -> ratings + delivery check"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = DateRangeInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        return Response(reports.reviews_report(date_from=data.get("date_from"), date_to=data.get("date_to")))


class SupportReportAPIView(APIView):
    """#A  POST /api/v1/admin/reports/support/  {"date_from", "date_to"}  -> help tickets"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = DateRangeInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        return Response(reports.support_report(date_from=data.get("date_from"), date_to=data.get("date_to")))


class SupplierReportAPIView(APIView):
    """#A  POST /api/v1/admin/reports/suppliers/  {"date_from", "date_to", "limit"}  -> supplier performance"""

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = SupplierReportInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        rows = reports.supplier_report(date_from=data.get("date_from"), date_to=data.get("date_to"), limit=data["limit"])
        return Response({"results": rows})


# ===========================================================================
# CSV exports  (#A)  -> the answer is a .csv file, not JSON
# ===========================================================================

class ExportAPIView(APIView):
    """
    #A  POST /api/v1/admin/exports/<name>/  {"date_from", "date_to", "status", "role"}
    Each URL sets `build` to one function of adminpanel/exports.py.
    """

    permission_classes = [IsAdmin]
    throttle_scope = "exports"
    build = None
    name = ""

    def post(self, request):
        serializer = ExportInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        file_name, header, rows = type(self).build(serializer.validated_data)
        log_action(request, action="export.csv", target=None, after={"export": file_name, **{
            key: str(value) for key, value in serializer.validated_data.items()
        }})
        return exports.csv_response(file_name, header, rows)


class UsersExportAPIView(ExportAPIView):
    """#A  POST /api/v1/admin/exports/users/  {"role", "date_from", "date_to"}  (date joined)"""

    build = exports.users_rows


class SuppliersExportAPIView(ExportAPIView):
    """#A  POST /api/v1/admin/exports/suppliers/  {"status", "date_from", "date_to"}"""

    build = exports.suppliers_rows


class PaymentsExportAPIView(ExportAPIView):
    """#A  POST /api/v1/admin/exports/payments/  {"status", "date_from", "date_to"}"""

    build = exports.payments_rows


class RequestsExportAPIView(ExportAPIView):
    """#A  POST /api/v1/admin/exports/requests/  {"status", "date_from", "date_to"}  (submit date)"""

    build = exports.requests_rows


class AuditLogsExportAPIView(ExportAPIView):
    """#A  POST /api/v1/admin/exports/audit-logs/  {"date_from", "date_to"}"""

    build = exports.audit_logs_rows
