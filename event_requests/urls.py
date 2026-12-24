"""
Event request URLs. No ids in URLs: ids go in the JSON body.

#C customer: build and track event requests (package of services)
#A admin:    request inbox, matching suppliers, sending leads, connecting
#S supplier: leads received from admin
"""
from django.urls import path

from . import views

urlpatterns = [
    # ----- #C customer -----
    path("customer/requests/search/", views.MyRequestSearchAPIView.as_view()),
    path("customer/requests/create/", views.MyRequestCreateAPIView.as_view()),
    path("customer/requests/detail/", views.MyRequestDetailAPIView.as_view()),
    path("customer/requests/update/", views.MyRequestUpdateAPIView.as_view()),
    path("customer/requests/delete/", views.MyRequestDeleteAPIView.as_view()),
    path("customer/requests/submit/", views.MyRequestSubmitAPIView.as_view()),
    path("customer/requests/fee/create-order/", views.MyRequestFeeCreateOrderAPIView.as_view()),
    path("customer/requests/fee/verify/", views.MyRequestFeeVerifyAPIView.as_view()),
    path("customer/requests/cancel/", views.MyRequestCancelAPIView.as_view()),
    path("customer/requests/confirm/", views.MyRequestConfirmAPIView.as_view()),
    path("customer/requests/lead-decision/", views.MyLeadDecisionAPIView.as_view()),
    path("customer/requests/timeline/", views.MyRequestTimelineAPIView.as_view()),
    path("customer/requests/items/add/", views.MyItemAddAPIView.as_view()),
    path("customer/requests/items/update/", views.MyItemUpdateAPIView.as_view()),
    path("customer/requests/items/remove/", views.MyItemRemoveAPIView.as_view()),
    # ----- #A admin -----
    path("admin/requests/search/", views.AdminRequestSearchAPIView.as_view()),
    path("admin/requests/counts/", views.AdminRequestCountsAPIView.as_view()),
    path("admin/requests/detail/", views.AdminRequestDetailAPIView.as_view()),
    path("admin/requests/assign/", views.AdminRequestAssignAPIView.as_view()),
    path("admin/requests/update/", views.AdminRequestUpdateAPIView.as_view()),
    path("admin/requests/change-status/", views.AdminRequestChangeStatusAPIView.as_view()),
    path("admin/requests/notes/add/", views.AdminRequestNoteAddAPIView.as_view()),
    path("admin/requests/suggest-suppliers/", views.AdminSuggestSuppliersAPIView.as_view()),
    path("admin/requests/send-to-suppliers/", views.AdminSendLeadsAPIView.as_view()),
    path("admin/requests/connect/", views.AdminConnectAPIView.as_view()),
    # ----- #S supplier -----
    path("supplier/dashboard/", views.SupplierDashboardAPIView.as_view()),
    path("supplier/leads/search/", views.MyLeadSearchAPIView.as_view()),
    path("supplier/leads/detail/", views.MyLeadDetailAPIView.as_view()),
    path("supplier/leads/accept/", views.MyLeadAcceptAPIView.as_view()),
    path("supplier/leads/decline/", views.MyLeadDeclineAPIView.as_view()),
    path("supplier/leads/quote/", views.MyLeadQuoteAPIView.as_view()),
    path("supplier/leads/mark-done/", views.MyLeadMarkDoneAPIView.as_view()),
]
