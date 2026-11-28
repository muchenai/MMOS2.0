"""Frozen candidate reads, per-record processing receipts, and durable retry requests."""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


class CandidateSyncJob(models.Model):
    class Kind(models.TextChoices):
        REGULAR = "regular", "常规新增"
        REFRESH = "refresh", "已知记录刷新"
        SUPPLEMENT = "supplement", "人事补采"
        ARRIVAL = "arrival", "到岗区间同步"

    class State(models.TextChoices):
        PENDING = "PENDING", "待执行"
        RUNNING = "RUNNING", "处理中"
        PARTIAL = "PARTIAL", "部分完成"
        FAILED = "FAILED", "失败"
        SUCCEEDED = "SUCCEEDED", "完成"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    request_scope = models.CharField(max_length=80)
    request_key = models.CharField(max_length=128)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    phase = models.CharField(max_length=8, default="source")
    source = models.CharField(max_length=64)
    business_date = models.DateField()
    conditions = models.JSONField(default=dict)
    configuration_digest = models.CharField(max_length=64)
    mapping_version = models.PositiveIntegerField()
    state = models.CharField(max_length=10, choices=State.choices, default=State.PENDING)
    refresh_through = models.PositiveBigIntegerField(default=0)
    cursor = models.CharField(max_length=1024, blank=True)
    seen_cursors = models.JSONField(default=list)
    page_count = models.PositiveIntegerField(default=0)
    read_revision = models.PositiveIntegerField(default=0)
    expected_total = models.PositiveIntegerField(null=True)
    read_complete = models.BooleanField(default=False)
    lease_token = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True)
    error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True)

    class Meta:
        default_permissions = ()
        permissions = [
            ("view_candidate_sync", "查看正式候选同步"),
            ("sync_candidates", "执行正式候选同步"),
            ("supplement_candidates", "补采正式候选"),
            ("retry_candidate_sync", "重试正式候选同步"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["request_scope", "request_key"], name="candidate_job_request_uq"
            ),
            models.CheckConstraint(
                condition=Q(attempt_count__lte=4), name="candidate_job_attempts"
            ),
        ]
        indexes = [
            models.Index(fields=["state", "next_attempt_at"], name="candidate_job_pending_idx"),
            models.Index(
                fields=["source", "kind", "completed_at"], name="candidate_job_recent_idx"
            ),
        ]

    def __str__(self):
        return f"CandidateSyncJob:{self.pk}"


class CandidateSyncItem(models.Model):
    class State(models.TextChoices):
        PENDING = "PENDING", "待处理"
        APPLIED = "APPLIED", "事实已保存"
        COMPLETE = "COMPLETE", "处理完成"
        FAILED = "FAILED", "待重试"

    job = models.ForeignKey(CandidateSyncJob, on_delete=models.PROTECT, related_name="items")
    record_id = models.CharField(max_length=128)
    snapshot = models.JSONField(default=dict)
    observed_at = models.DateTimeField()
    source_modified_ms = models.PositiveBigIntegerField(null=True)
    read_revision = models.PositiveIntegerField(default=0)
    from_known_refresh = models.BooleanField(default=False)
    state = models.CharField(max_length=10, choices=State.choices, default=State.PENDING)
    outcome = models.CharField(max_length=16, blank=True)
    issue = models.CharField(max_length=64, blank=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["job", "record_id"], name="candidate_job_item_uq"),
        ]

    def __str__(self):
        return f"CandidateSyncItem:{self.pk}"


class CandidateSyncRetryRequest(models.Model):
    job = models.ForeignKey(CandidateSyncJob, on_delete=models.PROTECT)
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    request_key = models.CharField(max_length=128)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["requester", "request_key"], name="candidate_retry_key_uq"
            )
        ]

    def __str__(self):
        return f"CandidateSyncRetryRequest:{self.pk}"
