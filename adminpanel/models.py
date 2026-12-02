from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    """
    One row for every admin action: who did what, to which record, and why.
    Rows are never edited or deleted from the API.
    """

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="audit_logs",
    )
    action = models.CharField(max_length=60)          # e.g. "supplier.approve"
    target_type = models.CharField(max_length=60)     # e.g. "SupplierProfile"
    target_id = models.CharField(max_length=40)
    reason = models.TextField(blank=True)
    before = models.JSONField(default=dict, blank=True)
    after = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["target_type", "target_id"]),
            models.Index(fields=["action"]),
        ]

    def __str__(self):
        return f"{self.action} {self.target_type}#{self.target_id}"
