"""PM-owned attendance facts. Legacy tables remain immutable during cutover."""

from django.db import models


def target_xor():
    return models.Q(project__isnull=False, department__isnull=True) | models.Q(
        project__isnull=True, department__isnull=False
    )


class AttendanceMonth(models.Model):
    owner_pm = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    month = models.DateField()
    version = models.PositiveIntegerField(default=1)

    class Meta:
        default_permissions = ()
        permissions = [
            ("manage_attendance_scope", "维护出勤责任范围"),
            ("view_attendance_month_summary", "查看全量人员月度出勤汇总"),
            ("reconcile_attendance_duplicates", "核对跨 PM 疑似重复出勤"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["owner_pm", "month"], name="attendance_pm_month_uq")
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class AttendanceResponsibility(models.Model):
    owner_pm = models.ForeignKey(
        "hr.Person", on_delete=models.PROTECT, related_name="attendance_responsibilities"
    )
    project = models.ForeignKey("annotation.Project", null=True, on_delete=models.PROTECT)
    department = models.ForeignKey("organization.Organization", null=True, on_delete=models.PROTECT)
    from_month = models.DateField()
    to_month = models.DateField(null=True)
    active = models.BooleanField(default=True)
    pa_delegates = models.ManyToManyField("hr.Person", related_name="attendance_delegations")
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey("iam.User", null=True, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=target_xor(), name="attendance_scope_target_xor"),
            models.CheckConstraint(
                condition=models.Q(to_month__isnull=True)
                | models.Q(to_month__gte=models.F("from_month")),
                name="attendance_scope_month_order",
            ),
        ]
        indexes = [models.Index(fields=["owner_pm", "from_month"])]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class AttendanceMonthChange(models.Model):
    month = models.ForeignKey(AttendanceMonth, on_delete=models.PROTECT, related_name="changes")
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    submitted_at = models.DateTimeField()
    business_submitted_at = models.DateTimeField(null=True, blank=True)
    late = models.BooleanField(default=False)
    kind = models.CharField(max_length=16, default="ONLINE")
    status = models.CharField(max_length=24, default="QUEUED")
    approval_type = models.CharField(max_length=32, default="PM_MONTH_ATTENDANCE")
    source_snapshot = models.JSONField(default=dict)
    intent = models.JSONField(default=dict)
    preview_snapshot = models.JSONField(default=dict)
    idempotency_key = models.UUIDField(unique=True)
    confirm_key = models.UUIDField(null=True, unique=True)
    confirm_intent = models.JSONField(default=dict)
    confirmed_at = models.DateTimeField(null=True)
    version = models.PositiveIntegerField(default=1)
    attempt = models.PositiveSmallIntegerField(default=0)
    dispatch_attempt = models.PositiveSmallIntegerField(default=0)
    dispatch_status = models.CharField(max_length=16, default="READY")
    dispatch_token = models.CharField(max_length=36, blank=True)
    dispatched_at = models.DateTimeField(null=True)
    lease_token = models.CharField(max_length=36, blank=True)
    lease_expires_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    error_code = models.CharField(max_length=64, blank=True)
    missing_columns = models.JSONField(default=list)
    valid_count = models.PositiveIntegerField(default=0)
    error_count = models.PositiveIntegerField(default=0)
    reviewer = models.ForeignKey(
        "iam.User", null=True, on_delete=models.PROTECT, related_name="attendance_month_reviews"
    )
    reviewed_at = models.DateTimeField(null=True)
    review_reason = models.TextField(blank=True)
    review_intent = models.JSONField(default=dict)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["month"],
                condition=models.Q(
                    kind="ONLINE", status__in=["QUEUED", "RUNNING", "PREVIEW", "PENDING_REVIEW"]
                ),
                name="attendance_month_active_online_uq",
            )
        ]
        indexes = [models.Index(fields=["month", "submitted_at"])]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class AttendanceMonthRow(models.Model):
    change = models.ForeignKey(AttendanceMonthChange, on_delete=models.PROTECT, related_name="rows")
    ordinal = models.PositiveIntegerField()
    project = models.ForeignKey("annotation.Project", null=True, on_delete=models.PROTECT)
    department = models.ForeignKey("organization.Organization", null=True, on_delete=models.PROTECT)
    person = models.ForeignKey("hr.Person", null=True, on_delete=models.PROTECT)
    employee_no = models.CharField(max_length=64, blank=True)
    name = models.CharField(max_length=128, blank=True)
    role = models.CharField(max_length=32, blank=True)
    values = models.JSONField(default=dict)
    raw_values = models.JSONField(default=dict)
    errors = models.JSONField(default=list)
    scope_snapshot = models.JSONField(default=dict)
    action = models.CharField(max_length=16, default="UPSERT")
    source_record_key = models.CharField(max_length=256, blank=True)
    expected_effective_id = models.BigIntegerField(null=True)
    expected_effective_version = models.PositiveIntegerField(null=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["change", "ordinal"], name="attendance_month_row_ordinal_uq"
            )
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class AttendanceMonthEffective(models.Model):
    month = models.ForeignKey(
        AttendanceMonth, on_delete=models.PROTECT, related_name="effective_rows"
    )
    project = models.ForeignKey("annotation.Project", null=True, on_delete=models.PROTECT)
    department = models.ForeignKey("organization.Organization", null=True, on_delete=models.PROTECT)
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    row = models.ForeignKey(AttendanceMonthRow, on_delete=models.PROTECT)
    values = models.JSONField(default=dict)
    effective_at = models.DateTimeField()
    submitted_at = models.DateTimeField()
    is_removed = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=target_xor(), name="attendance_effective_target_xor"),
            models.UniqueConstraint(
                fields=["month", "project", "person"],
                condition=models.Q(project__isnull=False),
                name="attendance_month_project_person_uq",
            ),
            models.UniqueConstraint(
                fields=["month", "department", "person"],
                condition=models.Q(department__isnull=False),
                name="attendance_month_dept_person_uq",
            ),
        ]
        indexes = [models.Index(fields=["person", "month"])]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class AttendanceDuplicateReview(models.Model):
    month = models.DateField()
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    fingerprint = models.CharField(max_length=64)
    outcome = models.CharField(max_length=32)
    note = models.TextField(blank=True)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["month", "person", "project", "fingerprint"],
                name="attendance_duplicate_fingerprint_uq",
            )
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class AttendanceLegacyMapping(models.Model):
    legacy_effective = models.OneToOneField(
        "annotation.EffectiveMonthlyAttendance", on_delete=models.PROTECT
    )
    month_effective = models.ForeignKey(AttendanceMonthEffective, on_delete=models.PROTECT)
    source_digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    actor = models.ForeignKey("iam.User", null=True, on_delete=models.PROTECT)

    class Meta:
        default_permissions = ()

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"
