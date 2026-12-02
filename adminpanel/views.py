"""
Admin panel APIs (admin only).

#A = admin
"""
import math

from rest_framework.response import Response
from rest_framework.views import APIView

from common.permissions import IsAdmin

from .models import AuditLog
from .serializers import AuditLogSearchInputSerializer, AuditLogSerializer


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
        if filters.get("date_from"):
            logs = logs.filter(created_at__date__gte=filters["date_from"])
        if filters.get("date_to"):
            logs = logs.filter(created_at__date__lte=filters["date_to"])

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
