"""Durable read-only attendance approval requests and resumable history scans."""

from django.db import models
from django.db.models import Q


class AttendanceApprovalRead(models.Model):
    config = models.ForeignKey("integration.FeishuSyncConfig", on_delete=models.PROTECT)
    config_version = models.PositiveIntegerField()
    instance_code = models.CharField(max_length=128)
    approval_code = models.CharField(max_length=128)
    request_key = models.CharField(max_length=200)
    generation = models.PositiveIntegerField(default=1)
    processed_generation = models.PositiveIntegerField(default=0)
    state = models.CharField(max_length=16, default="pending")
    attempt_count = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True)
    lease_token = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    error_code = models.CharField(max_length=64, blank=True)
    last_success_at = models.DateTimeField(null=True)
    last_success_fields = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["config", "instance_code"], name="attendance_approval_read_instance_uq"
            ),
            models.CheckConstraint(
                condition=Q(attempt_count__lte=4), name="attendance_approval_read_attempts"
            ),
        ]
        indexes = [
            models.Index(fields=["state", "next_attempt_at"], name="attendance_approval_read_due")
        ]

    def __str__(self):
        return f"AttendanceApprovalRead:{self.pk}"


class AttendanceApprovalHistory(models.Model):
    config = models.ForeignKey("integration.FeishuSyncConfig", on_delete=models.PROTECT)
    config_version = models.PositiveIntegerField()
    approval_code = models.CharField(max_length=128)
    request_key = models.CharField(max_length=128)
    start_at = models.DateTimeField()
    through_at = models.DateTimeField()
    cursor_at = models.DateTimeField()
    page_token = models.CharField(max_length=4096, blank=True)
    seen_tokens = models.JSONField(default=list)
    state = models.CharField(max_length=16, default="pending")
    attempt_count = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True)
    lease_token = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    error_code = models.CharField(max_length=64, blank=True)
    discovered_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["config", "approval_code", "request_key"],
                name="attendance_approval_history_key_uq",
            ),
            models.CheckConstraint(
                condition=Q(attempt_count__lte=4), name="attendance_approval_history_attempts"
            ),
        ]

    def __str__(self):
        return f"AttendanceApprovalHistory:{self.pk}"


class AttendanceApprovalHistoryItem(models.Model):
    """A batch needs one successful read at or after the generation it requested."""

    history = models.ForeignKey(
        AttendanceApprovalHistory, on_delete=models.CASCADE, related_name="items"
    )
    read = models.ForeignKey(AttendanceApprovalRead, on_delete=models.PROTECT)
    generation = models.PositiveIntegerField()

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["history", "read"], name="attendance_history_read_uq")
        ]

    def __str__(self):
        return f"AttendanceApprovalHistoryItem:{self.pk}"
