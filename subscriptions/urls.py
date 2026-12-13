"""
Subscription URLs. Mounted under /api/v1/ in config/urls.py.
No ids in URLs: send {"id": ...} in the JSON body.

#A = admin   #S = supplier
"""
from django.urls import path

from . import views

urlpatterns = [
    path("pub/subscription/plans/", views.PublicSubscriptionPlanListAPIView.as_view(), name="public-subscription-plans"),
    
    # ---- #S supplier --------------------------------------------------------
    path("subscriptions/plans/", views.PlanListAPIView.as_view(), name="subscription-plans"),
    path("supplier/subscription/", views.MySubscriptionAPIView.as_view(), name="supplier-subscription"),
    path("supplier/subscription/history/", views.MySubscriptionHistoryAPIView.as_view(), name="supplier-subscription-history"),

    # ---- #A admin: plans ----------------------------------------------------
    path("admin/subscriptions/plans/", views.AdminPlanListAPIView.as_view(), name="admin-plans"),
    path("admin/subscriptions/plans/create/", views.AdminPlanCreateAPIView.as_view(), name="admin-plan-create"),
    path("admin/subscriptions/plans/detail/", views.AdminPlanDetailAPIView.as_view(), name="admin-plan-detail"),
    path("admin/subscriptions/plans/update/", views.AdminPlanUpdateAPIView.as_view(), name="admin-plan-update"),
    path("admin/subscriptions/plans/delete/", views.AdminPlanDeleteAPIView.as_view(), name="admin-plan-delete"),

    # ---- #A admin: supplier subscriptions -----------------------------------
    path("admin/subscriptions/search/", views.AdminSubscriptionSearchAPIView.as_view(), name="admin-subscription-search"),
    path("admin/subscriptions/activate/", views.AdminSubscriptionActivateAPIView.as_view(), name="admin-subscription-activate"),
    path("admin/subscriptions/extend/", views.AdminSubscriptionExtendAPIView.as_view(), name="admin-subscription-extend"),
    path("admin/subscriptions/cancel/", views.AdminSubscriptionCancelAPIView.as_view(), name="admin-subscription-cancel"),
]
