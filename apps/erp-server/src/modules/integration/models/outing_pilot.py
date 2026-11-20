from django.conf import settings
from django.db import models


class FeishuOutingTestRequest(models.Model):
    """Durable receipt keyed by Feishu definition and request UUID."""

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    config = models.ForeignKey("integration.FeishuSyncConfig", on_delete=models.PROTECT)
    config_version = models.PositiveIntegerField()
    request_uuid = models.UUIDField(unique=True)
    definition_code = models.CharField(max_length=36)
    context_hash = models.CharField(max_length=64)
    draft = models.JSONField()
    state = models.CharField(max_length=20, default="QUEUED")
    upstream_instance_code = models.CharField(max_length=128, blank=True)
    upstream_serial_number = models.CharField(max_length=64, blank=True)
    upstream_status = models.CharField(max_length=16, blank=True)
    approver_seen = models.BooleanField(default=False)
    latest_event_version = models.PositiveBigIntegerField(default=0)
    send_attempts = models.PositiveSmallIntegerField(default=0)
    read_failures = models.PositiveSmallIntegerField(default=0)
    lease_until = models.DateTimeField(null=True, blank=True)
    due_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_error_code = models.CharField(max_length=48, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        permissions = [("submit_outing_approval", "发起本人飞书外出申请")]
        constraints = [
            models.UniqueConstraint(
                fields=["config", "upstream_instance_code"],
                condition=~models.Q(upstream_instance_code=""),
                name="outing_test_upstream_once",
            ),
        ]

    def __str__(self):
        return f"FeishuOutingTestRequest:{self.pk}"
