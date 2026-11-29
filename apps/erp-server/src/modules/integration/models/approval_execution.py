"""Approval execution policy and leased work, independent of directory authority."""

from django.conf import settings
from django.db import models


def approval_execution_types():
    return ["PROBATION_CONVERSION", "POSITION_TRANSFER", "RESIGNATION"]


class ApprovalExecutionPolicy(models.Model):
    config = models.OneToOneField(
        "integration.FeishuSyncConfig",
        on_delete=models.PROTECT,
        related_name="approval_execution_policy",
    )
    version = models.PositiveIntegerField(default=1)
    enabled = models.BooleanField(default=False)
    enabled_types = models.JSONField(default=approval_execution_types)
    started_at = models.DateTimeField(null=True, blank=True)
    personal_info_started_at = models.DateTimeField(null=True, blank=True)
    principal = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    valid_until = models.DateTimeField(null=True, blank=True)
    scan_cursor_at = models.DateTimeField(null=True, blank=True)
    scan_state = models.JSONField(default=dict)
    scan_lease_until = models.DateTimeField(null=True, blank=True)
    scan_fence = models.UUIDField(null=True, blank=True)
    last_scan_at = models.DateTimeField(null=True, blank=True)
    last_scan_error = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        permissions = [("configure_hr_approvals", "配置人事审批自动生效")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(version__gte=1), name="approval_policy_version"
            ),
            models.CheckConstraint(
                condition=models.Q(enabled=False)
                | models.Q(
                    started_at__isnull=False,
                    principal__isnull=False,
                    valid_until__isnull=False,
                ),
                name="approval_policy_enabled_valid",
            ),
        ]

    def __str__(self):
        return f"HR approval policy {self.pk} (config {self.config_id})"


class ApprovalExecutionJob(models.Model):
    policy = models.ForeignKey(
        ApprovalExecutionPolicy, on_delete=models.PROTECT, related_name="jobs"
    )
    config = models.ForeignKey("integration.FeishuSyncConfig", on_delete=models.PROTECT)
    instance_code = models.CharField(max_length=128)
    approval_code = models.CharField(max_length=128)
    observation = models.ForeignKey(
        "integration.IntegrationInboxEvent",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="execution_observation_jobs",
    )
    confirmed_event = models.ForeignKey(
        "integration.IntegrationInboxEvent",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="current_execution_jobs",
    )
    state = models.CharField(max_length=32, default="PENDING")
    source_created_at = models.DateTimeField(null=True, blank=True)
    effective_at = models.DateTimeField(null=True, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    lease_until = models.DateTimeField(null=True, blank=True)
    fence = models.UUIDField(null=True, blank=True)
    attempt_count = models.PositiveIntegerField(default=0)
    round_attempt_count = models.PositiveIntegerField(default=0)
    enqueue_attempts = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=64, blank=True)
    remote_status = models.CharField(max_length=32, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["policy", "instance_code"], name="approval_job_instance"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    state__in=[
                        "PENDING",
                        "RUNNING",
                        "PENDING_APPROVAL",
                        "WAITING",
                        "APPLIED",
                        "REVIEW_REQUIRED",
                        "FAILED",
                        "CANCELED",
                        "COMPENSATION_REQUIRED",
                        "BEFORE_CUTOFF",
                    ]
                ),
                name="approval_job_known_state",
            ),
        ]
        indexes = [models.Index(fields=["state", "next_attempt_at"], name="approval_job_due_idx")]

    def __str__(self):
        return f"HR approval job {self.pk}: {self.state}"


class ApprovalExecutionCommand(models.Model):
    policy = models.ForeignKey(ApprovalExecutionPolicy, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=128)
    request_digest = models.CharField(max_length=64)
    result = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["policy", "actor", "idempotency_key"],
                name="approval_policy_command_unique",
            )
        ]

    def __str__(self):
        return f"HR approval command {self.pk} (policy {self.policy_id})"
