from django.db import models


class MonthlyAttendanceSubmission(models.Model):
    batch = models.ForeignKey(
        "annotation.AttendanceBatch",
        null=True,
        on_delete=models.PROTECT,
        related_name="submissions",
    )
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    month = models.DateField()
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    submitted_at = models.DateTimeField()
    business_submitted_at = models.DateTimeField(null=True, blank=True)
    source_kind = models.CharField(max_length=16)
    kind = models.CharField(max_length=16, default="WHOLE")
    version = models.PositiveIntegerField(default=1)
    edited_from = models.ForeignKey("MonthlyAttendanceRow", null=True, on_delete=models.PROTECT)
    review_intent = models.JSONField(default=dict)
    reviewer = models.ForeignKey(
        "iam.User", null=True, on_delete=models.PROTECT, related_name="attendance_reviews"
    )
    reviewed_at = models.DateTimeField(null=True)
    review_reason = models.TextField(blank=True)
    source_snapshot = models.JSONField(default=dict)
    roster_snapshot = models.JSONField(default=list)
    intent = models.JSONField()
    idempotency_key = models.UUIDField(unique=True)
    read_status = models.CharField(max_length=16, default="QUEUED")
    approval_status = models.CharField(max_length=24, default="NOT_REQUIRED")
    late = models.BooleanField(default=False)
    missing_columns = models.JSONField(default=list)
    error_code = models.CharField(max_length=64, blank=True)
    valid_count = models.PositiveIntegerField(default=0)
    error_count = models.PositiveIntegerField(default=0)
    finished_at = models.DateTimeField(null=True)
    attempt = models.PositiveSmallIntegerField(default=0)
    dispatch_attempt = models.PositiveSmallIntegerField(default=0)
    dispatched_at = models.DateTimeField(null=True)
    dispatch_token = models.CharField(max_length=36, blank=True)
    dispatch_status = models.CharField(max_length=16, default="READY")
    lease_token = models.CharField(max_length=36, blank=True)
    lease_expires_at = models.DateTimeField(null=True)

    class Meta:
        permissions = [
            ("view_monthly_attendance", "查看项目月度出勤"),
            ("submit_monthly_attendance", "提交项目月度出勤"),
            ("review_monthly_attendance", "审核逾期项目月度出勤"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "month"],
                condition=models.Q(kind="WHOLE")
                & (
                    models.Q(read_status__in=["QUEUED", "RUNNING"])
                    | models.Q(approval_status="PENDING_REVIEW")
                ),
                name="attendance_active_project_month_uq",
            )
        ]
        indexes = [
            models.Index(fields=["project", "month", "submitted_at"]),
            models.Index(fields=["read_status", "finished_at"], name="att_sub_state_finished_idx"),
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class MonthlyAttendanceRow(models.Model):
    submission = models.ForeignKey(
        MonthlyAttendanceSubmission, on_delete=models.PROTECT, related_name="rows"
    )
    ordinal = models.PositiveIntegerField()
    source_record_key = models.CharField(max_length=256, blank=True)
    person_key = models.CharField(max_length=128, blank=True)
    employee_no = models.CharField(max_length=64, blank=True)
    name = models.CharField(max_length=128, blank=True)
    role = models.CharField(max_length=32, blank=True)
    raw_values = models.JSONField(default=dict)
    values = models.JSONField(default=dict)
    errors = models.JSONField(default=list)
    updated = models.BooleanField(default=False)
    effective_at = models.DateTimeField(null=True)
    replaces = models.ForeignKey("self", null=True, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["submission", "ordinal"], name="attendance_submission_row_uq"
            )
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class EffectiveMonthlyAttendance(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    month = models.DateField()
    person_key = models.CharField(max_length=128)
    role = models.CharField(max_length=32)
    row = models.OneToOneField(MonthlyAttendanceRow, on_delete=models.PROTECT)
    values = models.JSONField(default=dict)
    effective_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["project", "month", "person_key", "role"],
                name="attendance_effective_key_uq",
            )
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"
