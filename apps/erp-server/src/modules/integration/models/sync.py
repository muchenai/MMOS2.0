"""所属模块数据；历史 JSON 骨架仅保留存量结构，不代表业务实现完成。"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from modules.integration.types import (
    SyncBatchStatus,
    SyncClassification,
    SyncDirection,
    SyncEntityKind,
    SyncItemAction,
    SyncItemDecision,
    SyncItemStatus,
)


class IntegrationInboxEvent(models.Model):
    class InboxStatus(models.TextChoices):
        ACTIVE = "ACTIVE", "历史记录"
        RECEIVED = "RECEIVED", "已接收"
        PROCESSING = "PROCESSING", "处理中"
        PROCESSED = "PROCESSED", "已处理"
        FAILED = "FAILED", "处理失败"
        IGNORED_STALE = "IGNORED_STALE", "已忽略旧版本"
        CONFLICT = "CONFLICT", "事件冲突"
        OBSERVED = "OBSERVED", "仅观察留存"

    class Transport(models.TextChoices):
        HTTP_SIGNED = "HTTP_SIGNED", "HTTP 签名"
        SDK_WEBSOCKET = "SDK_WEBSOCKET", "SDK 长连接"
        API_CONFIRMED = "API_CONFIRMED", "官方详情核验"
        API_POLL = "API_POLL", "官方列表轮询"

    id = models.BigAutoField(primary_key=True)
    config = models.ForeignKey(
        "integration.FeishuSyncConfig", null=True, blank=True, on_delete=models.PROTECT
    )
    config_version = models.PositiveIntegerField(null=True, blank=True)
    app_id = models.CharField(max_length=64, null=True, blank=True)
    tenant = models.ForeignKey(
        "integration.FeishuTenant", null=True, blank=True, on_delete=models.PROTECT
    )
    external_event_id = models.CharField(max_length=128, null=True, blank=True)
    instance_code = models.CharField(max_length=128, null=True, blank=True)
    approval_code = models.CharField(max_length=128, null=True, blank=True)
    approval_status = models.CharField(max_length=32, null=True, blank=True)
    worker_token = models.UUIDField(null=True, blank=True)
    enqueue_attempts = models.PositiveIntegerField(default=0)
    round_attempt_count = models.PositiveIntegerField(default=0)
    lease_until = models.DateTimeField(null=True, blank=True)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    event_id = models.CharField(max_length=256, unique=True, null=True, blank=True)
    event_type = models.CharField(max_length=128, blank=True)
    provider = models.CharField(max_length=64, null=True, blank=True)
    transport = models.CharField(max_length=32, choices=Transport.choices, null=True, blank=True)
    execution_job = models.ForeignKey(
        "integration.ApprovalExecutionJob",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="confirmed_events",
    )
    execution_policy_version = models.PositiveIntegerField(null=True, blank=True)
    approval_created_at = models.DateTimeField(null=True, blank=True)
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
            models.CheckConstraint(
                condition=models.Q(transport__isnull=True)
                | models.Q(
                    transport__in=["HTTP_SIGNED", "SDK_WEBSOCKET", "API_CONFIRMED", "API_POLL"]
                ),
                name="inbox_transport_valid",
            ),
            models.CheckConstraint(
                condition=~models.Q(transport="SDK_WEBSOCKET", transport__isnull=False)
                | models.Q(
                    provider="FEISHU_APPROVAL_V1", provider__isnull=False, status="OBSERVED"
                ),
                name="inbox_websocket_observe_only",
            ),
            models.CheckConstraint(
                condition=~models.Q(status="OBSERVED")
                | models.Q(transport__in=["SDK_WEBSOCKET", "API_POLL"], transport__isnull=False),
                name="inbox_observation_transport",
            ),
            models.CheckConstraint(
                condition=~models.Q(transport="API_CONFIRMED", transport__isnull=False)
                | models.Q(
                    provider="FEISHU_APPROVAL_V1",
                    execution_job__isnull=False,
                    execution_policy_version__gte=1,
                    execution_policy_version__isnull=False,
                    approval_created_at__isnull=False,
                ),
                name="inbox_api_confirmation_valid",
            ),
            models.CheckConstraint(
                condition=~models.Q(provider="FEISHU_APPROVAL_V1")
                | models.Q(
                    config__isnull=False,
                    config_version__gte=1,
                    config_version__isnull=False,
                    app_id__isnull=False,
                    tenant__isnull=False,
                    external_event_id__isnull=False,
                    instance_code__isnull=False,
                    approval_code__isnull=False,
                    approval_status__isnull=False,
                    verified_at__isnull=False,
                    event_id__isnull=False,
                    payload_hash__isnull=False,
                ),
                name="inbox_approval_source_required",
            ),
            models.UniqueConstraint(
                fields=["provider", "event_key"],
                condition=models.Q(provider__isnull=False, event_key__isnull=False),
                name="inbox_provider_event_uq",
            ),
        ]
        indexes = [
            models.Index(fields=["config", "instance_code"], name="inbox_approval_instance_idx"),
            models.Index(
                fields=["config", "instance_code", "-event_version", "-id"],
                name="inbox_approval_latest_idx",
            ),
            models.Index(
                fields=["config", "approval_code", "instance_code", "-event_version", "-id"],
                condition=models.Q(provider="FEISHU_APPROVAL_V1", instance_code__isnull=False),
                name="inbox_approval_code_latest_idx",
            ),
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
    schema_version = models.PositiveSmallIntegerField(default=1)
    config = models.ForeignKey(
        "integration.FeishuSyncConfig",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="batches",
    )
    tenant = models.ForeignKey(
        "integration.FeishuTenant", null=True, blank=True, on_delete=models.PROTECT
    )
    app_id = models.CharField(max_length=64, null=True, blank=True)
    direction = models.CharField(
        max_length=16, choices=SyncDirection.choices, null=True, blank=True
    )
    version = models.PositiveIntegerField(default=1)
    config_version = models.PositiveIntegerField(null=True, blank=True)
    request_key = models.CharField(max_length=128, null=True, blank=True)
    preview_digest = models.CharField(max_length=64, blank=True, default="")
    authorization_version = models.PositiveBigIntegerField(null=True, blank=True)
    master_data_digest = models.CharField(max_length=64, blank=True, default="")
    completed_at = models.DateTimeField(null=True, blank=True)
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
        constraints = [
            models.UniqueConstraint(
                fields=["config", "requested_by", "request_key"],
                condition=models.Q(request_key__isnull=False),
                name="sync_preview_request_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(config_version__isnull=True) | models.Q(config_version__gte=1),
                name="sync_preview_config_version_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(schema_version__in=[1, 2]), name="sync_batch_schema_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(version__gte=1), name="sync_batch_version_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(schema_version=1)
                | models.Q(
                    config__isnull=False,
                    tenant__isnull=False,
                    app_id__isnull=False,
                    app_id__regex=r"^\S+$",
                    tenant_key__regex=r"^\S+$",
                    direction__isnull=False,
                    direction__in=SyncDirection.values,
                    status__in=SyncBatchStatus.values,
                ),
                name="sync_batch_structured_valid",
            ),
        ]
        indexes = [
            models.Index(
                fields=["config", "direction", "created_at"], name="sync_batch_config_dir_idx"
            )
        ]

    def __str__(self):
        return f"IntegrationSyncBatch:{self.pk}"

    def clean(self):
        if self.schema_version == 2 and self.config_id:
            config = self.config
            config.full_clean()
            if (self.tenant_id, self.app_id, self.tenant_key) != (
                config.tenant_id,
                config.app_id,
                config.tenant.tenant_key,
            ):
                raise ValidationError("批次应用与租户必须与配置一致")


class IntegrationSyncItem(models.Model):
    id = models.BigAutoField(primary_key=True)
    batch = models.ForeignKey(
        IntegrationSyncBatch, on_delete=models.PROTECT, related_name="sync_items"
    )
    entity_kind = models.CharField(max_length=16, choices=SyncEntityKind.choices)
    item_key = models.CharField(max_length=256)
    person = models.ForeignKey("hr.Person", null=True, blank=True, on_delete=models.PROTECT)
    organization = models.ForeignKey(
        "organization.Organization", null=True, blank=True, on_delete=models.PROTECT
    )
    position = models.ForeignKey(
        "organization.Position", null=True, blank=True, on_delete=models.PROTECT
    )
    external_id = models.CharField(max_length=128, blank=True, default="")
    action = models.CharField(max_length=16, choices=SyncItemAction.choices)
    classification = models.CharField(
        max_length=16, choices=SyncClassification.choices, blank=True, default=""
    )
    status = models.CharField(
        max_length=16, choices=SyncItemStatus.choices, default=SyncItemStatus.PENDING
    )
    version = models.PositiveIntegerField(default=1)
    expected_version = models.PositiveIntegerField(null=True, blank=True)
    payload_digest = models.CharField(max_length=64, blank=True, default="")
    decision = models.CharField(
        max_length=8, choices=SyncItemDecision.choices, blank=True, default=""
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="directory_item_decisions",
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    attempt_count = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=64, blank=True, default="")
    before_snapshot = models.JSONField(default=dict, blank=True)
    after_snapshot = models.JSONField(default=dict, blank=True)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "integration_sync_item"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(decision="", decided_by__isnull=True, decided_at__isnull=True)
                | models.Q(
                    decision__in=SyncItemDecision.values,
                    decided_by__isnull=False,
                    decided_at__isnull=False,
                ),
                name="sync_item_decision_proof_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(classification="")
                | models.Q(classification__in=SyncClassification.values),
                name="sync_item_classification_valid",
            ),
            models.UniqueConstraint(fields=["batch", "item_key"], name="sync_item_batch_key_uq"),
            models.CheckConstraint(
                condition=models.Q(
                    item_key__regex=r"^\S+$",
                    version__gte=1,
                    entity_kind__in=SyncEntityKind.values,
                    action__in=SyncItemAction.values,
                    status__in=SyncItemStatus.values,
                ),
                name="sync_item_values_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(entity_kind="PERSON", organization__isnull=True, position__isnull=True)
                    | models.Q(entity_kind="DEPARTMENT", person__isnull=True, position__isnull=True)
                    | models.Q(
                        entity_kind="POSITION", person__isnull=True, organization__isnull=True
                    )
                ),
                name="sync_item_target_kind_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["batch", "status"], name="sync_item_batch_status_idx"),
            models.Index(fields=["status", "next_attempt_at"], name="sync_item_retry_idx"),
        ]

    def __str__(self):
        return f"IntegrationSyncItem:{self.pk}"

    def clean(self):
        if not self.batch_id:
            return
        if self.batch.schema_version != 2 or not self.batch.config_id:
            raise ValidationError({"batch": "历史 JSON 批次不能补造结构化明细"})
        self.batch.full_clean()
        target = {
            "PERSON": self.person,
            "DEPARTMENT": self.organization,
            "POSITION": self.position,
        }.get(self.entity_kind)
        if target and target.company_id != self.batch.config.company_id:
            raise ValidationError("明细目标必须属于配置指定的公司")


class IntegrationSyncFailure(models.Model):
    id = models.BigAutoField(primary_key=True)
    batch = models.ForeignKey(
        IntegrationSyncBatch,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="failures",
    )
    item = models.ForeignKey(
        IntegrationSyncItem,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="failures",
    )
    event = models.ForeignKey(
        IntegrationInboxEvent,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="sync_failures",
    )
    attempt_no = models.PositiveIntegerField(null=True, blank=True)
    error_code = models.CharField(max_length=64, blank=True, default="")
    retryable = models.BooleanField(default=False)
    occurred_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "integration_sync_failure"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(attempt_no__isnull=True) | models.Q(attempt_no__gte=1),
                name="sync_failure_attempt_valid",
            ),
        ]

    def __str__(self):
        return f"IntegrationSyncFailure:{self.pk}"

    def clean(self):
        if self.item_id and self.batch_id != self.item.batch_id:
            raise ValidationError("失败明细必须属于同一批次")
        if self.event_id and self.event.verified_at is None:
            raise ValidationError({"event": "不能关联未核验事件"})
