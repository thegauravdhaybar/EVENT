"""
Support ticket URLs. Mounted under /api/v1/ in config/urls.py.
Customers and suppliers have the same 5 APIs under their own prefix.
"""
from django.urls import path

from common.permissions import IsCustomer, IsSupplier

from . import views


def role_urls(prefix, permission, role):
    """
    The same 5 APIs for one role, e.g. customer/support/tickets/create/.
    The ticket's role comes from the URL, not the account: a supplier is also a
    customer and keeps the two sides' tickets apart.
    """
    allow = {"permission_classes": [permission], "ticket_role": role}
    return [
        path(f"{prefix}/support/tickets/create/", views.TicketCreateAPIView.as_view(**allow)),
        path(f"{prefix}/support/tickets/search/", views.TicketSearchAPIView.as_view(**allow)),
        path(f"{prefix}/support/tickets/detail/", views.TicketDetailAPIView.as_view(**allow)),
        path(f"{prefix}/support/tickets/reply/", views.TicketReplyAPIView.as_view(**allow)),
        path(f"{prefix}/support/tickets/close/", views.TicketCloseAPIView.as_view(**allow)),
    ]


urlpatterns = [
    *role_urls("customer", IsCustomer, "CUSTOMER"),   # #C
    *role_urls("supplier", IsSupplier, "SUPPLIER"),   # #S
    # ---- #A admin ----------------------------------------------------------
    path("admin/support/tickets/search/", views.AdminTicketSearchAPIView.as_view()),
    path("admin/support/tickets/detail/", views.AdminTicketDetailAPIView.as_view()),
    path("admin/support/tickets/reply/", views.AdminTicketReplyAPIView.as_view()),
    path("admin/support/tickets/assign/", views.AdminTicketAssignAPIView.as_view()),
    path("admin/support/tickets/change-status/", views.AdminTicketChangeStatusAPIView.as_view()),
]
