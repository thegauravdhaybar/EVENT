"""
Notification URLs. Each role has its own prefix; the views are shared and each
user only sees their own notifications.
"""
from django.urls import path

from common.permissions import IsAdmin, IsCustomer, IsSupplier

from . import views


def role_urls(prefix, permission):
    """The same 6 APIs for one role, e.g. customer/notifications/search/."""
    allow = {"permission_classes": [permission]}
    return [
        path(f"{prefix}/notifications/search/", views.NotificationSearchAPIView.as_view(**allow)),
        path(f"{prefix}/notifications/unread-count/", views.NotificationUnreadCountAPIView.as_view(**allow)),
        path(f"{prefix}/notifications/mark-read/", views.NotificationMarkReadAPIView.as_view(**allow)),
        path(f"{prefix}/notifications/delete/", views.NotificationDeleteAPIView.as_view(**allow)),
        path(f"{prefix}/notifications/devices/register/", views.DeviceRegisterAPIView.as_view(**allow)),
        path(f"{prefix}/notifications/devices/unregister/", views.DeviceUnregisterAPIView.as_view(**allow)),
    ]


urlpatterns = [
    *role_urls("customer", IsCustomer),   # #C
    *role_urls("supplier", IsSupplier),   # #S
    *role_urls("admin", IsAdmin),         # #A
    path("admin/notifications/broadcast/", views.AdminBroadcastAPIView.as_view()),  # #A
]
