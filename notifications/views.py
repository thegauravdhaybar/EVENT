"""
Notification APIs.

#A = admin   #S = supplier   #C = customer
The same view classes serve each role under its own URL prefix
(customer/..., supplier/..., admin/...) with that role's permission, set in
urls.py. Every user only ever sees their own notifications.
"""
import math

from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from adminpanel.services import log_action
from common.permissions import IsAdmin
from config.housekeeping import run_for_user

from . import services
from .models import DeviceToken, Notification
from .serializers import (
    BroadcastInputSerializer,
    DeviceRegisterInputSerializer,
    DeviceUnregisterInputSerializer,
    IdsOrAllInputSerializer,
    MarkReadInputSerializer,
    NotificationSearchInputSerializer,
    NotificationSerializer,
)


class NotificationSearchAPIView(APIView):
    """#A #S #C  POST .../notifications/search/  {"is_read"?, "kind"?, "page", "page_size"}"""

    def post(self, request):
        serializer = NotificationSearchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data
        run_for_user(request.user)  # due reminders / review requests appear when the app opens

        notifications = Notification.objects.filter(user=request.user)
        if filters["is_read"] is not None:
            notifications = notifications.filter(is_read=filters["is_read"])
        if filters.get("kind"):
            notifications = notifications.filter(kind=filters["kind"])

        page, page_size = filters["page"], filters["page_size"]
        total = notifications.count()
        start = (page - 1) * page_size
        return Response({
            "count": total,
            "page": page,
            "page_size": page_size,
            "total_pages": math.ceil(total / page_size),
            "unread_count": Notification.objects.filter(user=request.user, is_read=False).count(),
            "results": NotificationSerializer(notifications[start:start + page_size], many=True).data,
        })


class NotificationUnreadCountAPIView(APIView):
    """#A #S #C  GET .../notifications/unread-count/  -> {"unread_count": 3}  (bell badge)"""

    def get(self, request):
        run_for_user(request.user)  # due reminders / review requests appear when the app opens
        return Response({"unread_count": services.unread_count(request.user)})


class NotificationDeleteAPIView(APIView):
    """#A #S #C  POST .../notifications/delete/  {"ids": [1, 2]}  or  {"all": true}  (only my own)"""

    def post(self, request):
        serializer = IdsOrAllInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        deleted = services.delete_notifications(request.user, ids=data.get("ids"), delete_all=data["all"])
        return Response({"deleted": deleted, "unread_count": services.unread_count(request.user)})


class NotificationMarkReadAPIView(APIView):
    """#A #S #C  POST .../notifications/mark-read/  {"ids": [1, 2]}  or  {"all": true}"""

    def post(self, request):
        serializer = MarkReadInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        notifications = Notification.objects.filter(user=request.user, is_read=False)
        if not data["all"]:
            notifications = notifications.filter(pk__in=data["ids"])
        updated = notifications.update(is_read=True, read_at=timezone.now())
        return Response({
            "marked": updated,
            "unread_count": Notification.objects.filter(user=request.user, is_read=False).count(),
        })


class DeviceRegisterAPIView(APIView):
    """
    #A #S #C  POST .../notifications/devices/register/  {"token", "platform": "ANDROID|IOS|WEB"}
    Call after login and whenever Firebase gives the app a new token.
    """

    def post(self, request):
        serializer = DeviceRegisterInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # A phone can change owner (logout / login as someone else): the token moves to the new user.
        DeviceToken.objects.update_or_create(
            token=data["token"],
            defaults={"user": request.user, "platform": data["platform"], "is_active": True},
        )
        return Response({"message": "Device registered."}, status=status.HTTP_201_CREATED)


class DeviceUnregisterAPIView(APIView):
    """#A #S #C  POST .../notifications/devices/unregister/  {"token"}  (call on logout)"""

    def post(self, request):
        serializer = DeviceUnregisterInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        DeviceToken.objects.filter(user=request.user, token=serializer.validated_data["token"]).delete()
        return Response({"message": "Device removed."})


class AdminBroadcastAPIView(APIView):
    """
    #A  POST /api/v1/admin/notifications/broadcast/
        {"audience": "ALL|SUPPLIER|CUSTOMER", "title", "body", "send_email": false}
    Announcement to every active user of that group (in-app + push, email optional).
    """

    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = BroadcastInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        users = User.objects.filter(is_active=True).exclude(role=User.Role.ADMIN)
        if data["audience"] != "ALL":
            users = users.filter(role=data["audience"])
        sent = services.broadcast(
            users=users, kind="announcement", title=data["title"], body=data["body"], email=data["send_email"]
        )
        log_action(
            request, action="notification.broadcast", target=None,
            after={"audience": data["audience"], "title": data["title"], "sent": sent},
        )
        return Response({"sent": sent}, status=status.HTTP_201_CREATED)
