"""
Call `log_action` from any admin API after it changes data:

    log_action(
        request,
        action="supplier.approve",
        target=profile,
        before={"approval_status": "PENDING"},
        after={"approval_status": "APPROVED"},
        reason="Documents checked",
    )
"""
from django.conf import settings

from .models import AuditLog


def get_client_ip(request):
    """
    Real client IP. X-Forwarded-For is trusted only for the number of proxies
    set in DJANGO_NUM_PROXIES, so users cannot fake their IP.
    """
    num_proxies = settings.REST_FRAMEWORK.get("NUM_PROXIES") or 0
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if num_proxies and forwarded:
        addresses = [address.strip() for address in forwarded.split(",")]
        return addresses[-min(num_proxies, len(addresses))]
    return request.META.get("REMOTE_ADDR")


def log_action(request, *, action, target, before=None, after=None, reason=""):
    return AuditLog.objects.create(
        actor=request.user if request.user.is_authenticated else None,
        action=action,
        target_type=target.__class__.__name__ if target is not None else "",
        target_id=str(target.pk) if target is not None else "",
        reason=reason or "",
        before=before or {},
        after=after or {},
        ip_address=get_client_ip(request),
    )
