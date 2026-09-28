"""所属模块数据；历史 JSON 骨架仅保留存量结构，不代表业务实现完成。"""

from django.conf import settings
from django.db import models


class IntegrationInboxEvent(models.Model):
    class InboxStatus(models.TextChoices):
        ACTIVE = "ACTIVE", "历史记录"
        RECEIVED = "RECEIVED", "已接收"
        PROCESSING = "PROCESSING", "处理中"
        PROCESSED = "PROCESSED", "已处理"
        FAILED = "FAILED", "处理失败"
        IGNORED_STALE = "IGNORED_STALE", "已忽略旧版本"
        CONFLICT = "CONFLICT", "事件冲突"

    id = models.BigAutoField(primary_key=True)
    event_id = models.CharField(max_length=256, unique=True, null=True, blank=True)
    event_type = models.CharField(max_length=128, blank=True)
    provider = models.CharField(max_length=64, null=True, blank=True)
    event_key = models.CharField(max_length=256, null=True, blank=True)
    resource_kind = models.CharField(max_length=32, null=True, blank=True)
    external_request_id = models.CharField(max_length=128, null=True, blank=True)
    correlation_key = models.CharField(max_length=256, null=True, blank=True)
    event_version = models.PositiveBigIntegerField(null=True, blank=True)
    payload_hash = models.CharField(max_length=64, null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    occurred_at = models.DateTimeField(null=True, blank=True)
    attempt_count = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=64, blank=True)
    last_error_at = models.DateTimeField(null=True, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=32,
        choices=InboxStatus.choices,
        default=InboxStatus.ACTIVE,
    )
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "integration_inbox_event"
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "event_key"],
                condition=models.Q(provider__isnull=False, event_key__isnull=False),
                name="inbox_provider_event_uq",
            )
        ]
        indexes = [
            models.Index(
                fields=["status", "updated_at"],
                name="inbox_status_updated_idx",
            ),
            models.Index(
                fields=["provider", "correlation_key", "event_version"],
                name="inbox_corr_version_idx",
            ),
        ]

    def __str__(self):
        return f"IntegrationInboxEvent:{self.pk}"


class IntegrationSyncBatch(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    mode = models.CharField(max_length=16, default="INITIAL")
    tenant_key = models.CharField(max_length=128, blank=True, default="")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="requested_directory_syncs",
    )
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="confirmed_directory_syncs",
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=64, blank=True, default="")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "integration_sync_batch"

    def __str__(self):
        return f"IntegrationSyncBatch:{self.pk}"


class IntegrationSyncFailure(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "integration_sync_failure"

    def __str__(self):
        return f"IntegrationSyncFailure:{self.pk}"
