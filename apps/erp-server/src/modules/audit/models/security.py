from django.conf import settings
from django.db import models


class AuditEvent(models.Model):
    """只追加安全事件，不保存 OAuth 原文、凭证、请求体或薪资明细。"""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.PROTECT,
        related_name="security_actions",
    )
    target_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.PROTECT,
        related_name="security_subject_events",
    )
    action = models.CharField(max_length=64)
    outcome = models.CharField(max_length=64)
    request_id = models.UUIDField(null=True)
    command_id = models.CharField(max_length=100, null=True)
    execution_id = models.UUIDField(null=True)
    grant_id = models.UUIDField(null=True)
    client_source = models.CharField(max_length=16, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["actor", "-created_at", "-id"], name="audit_actor_time_idx")
        ]
        permissions = [("view_all_audit_events", "查看所有用户的安全事件")]

    def __str__(self):
        return f"AuditEvent:{self.pk}"
