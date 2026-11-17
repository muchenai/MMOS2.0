from django.db import models


class AttendanceBatch(models.Model):
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    month = models.DateField()
    created_at = models.DateTimeField()
    business_submitted_at = models.DateTimeField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True)
    idempotency_key = models.UUIDField(unique=True)
    intent = models.JSONField()
    confirm_key = models.UUIDField(null=True, unique=True)
    confirm_intent = models.JSONField(default=dict)
    source_snapshot = models.JSONField(default=dict)
    validation_snapshot = models.JSONField(default=dict)
    role_choices = models.JSONField(default=dict)
    version = models.PositiveIntegerField(default=1)
    read_status = models.CharField(max_length=16, default="QUEUED")
    error_code = models.CharField(max_length=64, blank=True)
    missing_columns = models.JSONField(default=list)
    valid_count = models.PositiveIntegerField(default=0)
    error_count = models.PositiveIntegerField(default=0)
    finished_at = models.DateTimeField(null=True)
    attempt = models.PositiveSmallIntegerField(default=0)
    dispatch_attempt = models.PositiveSmallIntegerField(default=0)
    dispatch_status = models.CharField(max_length=16, default="READY")
    dispatch_token = models.CharField(max_length=36, blank=True)
    dispatched_at = models.DateTimeField(null=True)
    lease_token = models.CharField(max_length=36, blank=True)
    lease_expires_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [
            models.Index(fields=["actor", "created_at"]),
            models.Index(
                fields=["read_status", "finished_at"], name="att_batch_state_finished_idx"
            ),
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class AttendanceBatchRow(models.Model):
    batch = models.ForeignKey(AttendanceBatch, on_delete=models.PROTECT, related_name="rows")
    source_row = models.PositiveIntegerField()
    project = models.ForeignKey("annotation.Project", null=True, on_delete=models.PROTECT)
    raw_values = models.JSONField(default=dict)
    candidate = models.JSONField(default=dict)
    errors = models.JSONField(default=list)
    available_roles = models.JSONField(default=list)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["batch", "source_row"], name="attendance_batch_source_row_uq"
            )
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"
