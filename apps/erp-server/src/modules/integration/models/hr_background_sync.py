"""Durable background sync status for long-running HR Feishu sync operations."""

from django.db import models


class HrBackgroundSyncJob(models.Model):
    class Kind(models.TextChoices):
        PERSONNEL_SOURCE = "PERSONNEL_SOURCE", "飞书人员主库同步"
        ONBOARDING_OFFER = "ONBOARDING_OFFER", "飞书 Offer 源表同步"

    class State(models.TextChoices):
        PENDING = "pending", "已排队"
        RUNNING = "running", "同步中"
        SUCCEEDED = "succeeded", "已完成"
        FAILED = "failed", "同步失败"

    id = models.BigAutoField(primary_key=True)
    kind = models.CharField(max_length=32, choices=Kind.choices)
    state = models.CharField(max_length=16, choices=State.choices, default=State.PENDING)
    requested_by_id = models.BigIntegerField(null=True, blank=True)
    summary = models.JSONField(default=dict, blank=True)
    error_message = models.CharField(max_length=256, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "integration_hr_background_sync_job"
        default_permissions = ()
        indexes = [
            models.Index(fields=["kind", "state", "-created_at"], name="hr_bg_sync_kind_state_idx"),
        ]

    def __str__(self):
        return f"HrBackgroundSyncJob:{self.pk}:{self.kind}:{self.state}"
