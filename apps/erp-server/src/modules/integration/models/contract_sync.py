"""Durable contract source configuration and scan coordination."""

import uuid

from django.db import models
from django.db.models import Q


class ContractSource(models.Model):
    company = models.ForeignKey("organization.Organization", on_delete=models.PROTECT)
    tenant_key = models.CharField(max_length=128)
    app_id = models.CharField(max_length=128)
    app_profile = models.CharField(max_length=32, default="finance")
    base_id = models.CharField(max_length=256)
    table_id = models.CharField(max_length=256)
    view_id = models.CharField(max_length=256)
    field_mapping = models.JSONField(default=dict)
    mapping_version = models.PositiveIntegerField(default=1)
    schema_digest = models.CharField(max_length=64)
    generation = models.PositiveBigIntegerField(default=0)
    sync_enabled = models.BooleanField(default=False)
    deleted_at = models.DateTimeField(null=True, blank=True)
    weekday = models.PositiveSmallIntegerField(null=True, blank=True)
    scheduled_time = models.TimeField(null=True, blank=True)
    timezone = models.CharField(max_length=32, default="Asia/Shanghai")
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_success_job = models.ForeignKey(
        "integration.ContractSyncJob",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="successful_for_sources",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        permissions = [
            ("configure_contract_sources", "配置合同来源"),
            ("delete_contract_sources", "删除合同同步配置"),
            ("sync_contracts", "同步合同"),
            ("retry_contract_sync", "重试合同同步"),
            ("view_contract_sync", "查看合同同步"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant_key", "app_id", "base_id", "table_id", "view_id"],
                name="contract_source_identity_uq",
            ),
            models.CheckConstraint(
                condition=Q(app_profile="finance"), name="contract_source_finance_only"
            ),
            models.CheckConstraint(
                condition=Q(timezone="Asia/Shanghai"), name="contract_source_timezone"
            ),
            models.CheckConstraint(
                condition=Q(weekday__isnull=True) | Q(weekday__lte=6),
                name="contract_source_weekday",
            ),
            models.CheckConstraint(
                condition=Q(sync_enabled=False)
                | (Q(weekday__isnull=False) & Q(scheduled_time__isnull=False)),
                name="contract_source_schedule",
            ),
        ]

    def __str__(self):
        return f"ContractSource:{self.pk}"


class ContractSyncJob(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source = models.ForeignKey(ContractSource, on_delete=models.PROTECT, related_name="jobs")
    generation = models.PositiveBigIntegerField()
    mapping_version = models.PositiveIntegerField()
    request_key = models.CharField(max_length=128)
    state = models.CharField(
        max_length=16,
        default="PENDING",
        choices=[(s, s) for s in ("PENDING", "RUNNING", "SUCCEEDED", "PARTIAL", "FAILED")],
    )
    request_digest = models.CharField(max_length=64, blank=True, default="")
    configuration = models.JSONField(default=dict)
    retry_cycle = models.PositiveIntegerField(default=0)
    attempt_serial = models.PositiveIntegerField(default=0)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    lease_token = models.UUIDField(null=True, blank=True)
    lease_until = models.DateTimeField(null=True, blank=True)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=64, blank=True, default="")
    created_count = models.PositiveIntegerField(default=0)
    updated_count = models.PositiveIntegerField(default=0)
    unchanged_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    history_error_count = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["source", "generation"], name="contract_job_generation_uq"
            ),
            models.UniqueConstraint(
                fields=["source", "request_key"], name="contract_job_request_uq"
            ),
            models.UniqueConstraint(
                fields=["source"],
                condition=Q(state__in=["PENDING", "RUNNING"]),
                name="contract_job_active_uq",
            ),
            models.CheckConstraint(
                condition=Q(state__in=["PENDING", "RUNNING", "SUCCEEDED", "PARTIAL", "FAILED"]),
                name="contract_job_state",
            ),
            models.CheckConstraint(
                condition=Q(attempt_count__lte=4), name="contract_job_retry_bound"
            ),
            models.CheckConstraint(
                condition=Q(error_code="") | Q(error_code__regex=r"^[a-z][a-z0-9_]{0,63}$"),
                name="contract_job_error_code_shape",
            ),
        ]

    def __str__(self):
        return f"ContractSyncJob:{self.pk}"


class ContractSyncRetryRequest(models.Model):
    job = models.ForeignKey(
        ContractSyncJob, on_delete=models.PROTECT, related_name="retry_requests"
    )
    request_key = models.CharField(max_length=128)
    retry_cycle = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["job", "request_key"], name="contract_retry_request_uq"
            ),
        ]

    def __str__(self):
        return f"ContractSyncRetryRequest:{self.pk}"


class ContractSyncReceipt(models.Model):
    job = models.ForeignKey(ContractSyncJob, on_delete=models.PROTECT, related_name="receipts")
    source_record_id = models.CharField(max_length=256)
    baseline_digest = models.CharField(max_length=64, blank=True, default="")
    existed_before = models.BooleanField(default=False)
    current_digest = models.CharField(max_length=64, blank=True, default="")
    seen_attempt = models.PositiveIntegerField(default=0)
    outcome = models.CharField(max_length=16, blank=True, default="")
    error_code = models.CharField(max_length=64, blank=True, default="")
    error_field = models.CharField(max_length=128, blank=True, default="")

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["job", "source_record_id"], name="contract_receipt_row_uq"
            ),
        ]

    def __str__(self):
        return f"ContractSyncReceipt:{self.pk}"


class ContractSyncDiagnostic(models.Model):
    job = models.ForeignKey(
        ContractSyncJob, on_delete=models.PROTECT, related_name="diagnostic_history"
    )
    attempt_serial = models.PositiveIntegerField()
    source_record_id = models.CharField(max_length=256)
    error_code = models.CharField(max_length=64)
    error_field = models.CharField(max_length=128, blank=True, default="")

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["job", "attempt_serial", "source_record_id"],
                name="contract_diagnostic_attempt_row_uq",
            )
        ]

    def __str__(self):
        return f"ContractSyncDiagnostic:{self.pk}"


class ContractSyncScheduleCursor(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    last_source_id = models.PositiveBigIntegerField(default=0)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="contract_schedule_cursor_singleton")
        ]

    def __str__(self):
        return "ContractSyncScheduleCursor"
