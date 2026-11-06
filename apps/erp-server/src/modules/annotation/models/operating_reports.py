"""Human weekly facts. Decimal text preserves the confirmed, unrestricted input precision."""

from django.db import models


class OperatingWeeklyReport(models.Model):
    calculation_started_at = models.DateTimeField(null=True, blank=True)
    project = models.ForeignKey(
        "Project", on_delete=models.PROTECT, related_name="operating_reports"
    )
    week_start = models.DateField()
    checked_quantity = models.TextField()
    subsidy = models.TextField()
    extra_cost = models.TextField()
    deviation = models.TextField()
    measures = models.TextField()
    plan_quantity = models.TextField(null=True, blank=True)
    staffing_plan = models.TextField(blank=True)
    remarks = models.TextField(blank=True)
    pmo_comment = models.TextField(blank=True)
    version = models.PositiveIntegerField(default=1)
    comment_version = models.PositiveIntegerField(default=0)
    first_submitted_at = models.DateTimeField()
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        "iam.User", on_delete=models.PROTECT, related_name="created_operating_reports"
    )
    idempotency_key = models.CharField(max_length=200)
    request_digest = models.CharField(max_length=64)
    desired_version = models.PositiveIntegerField(default=1)
    calculation_status = models.CharField(max_length=16, default="PENDING")
    calculation_version = models.PositiveIntegerField(default=0)
    result = models.JSONField(default=dict, blank=True)
    computed_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=100, blank=True)

    class Meta:
        db_table = "annotation_operating_weekly_report"
        constraints = [
            models.UniqueConstraint(
                fields=["project", "week_start"], name="operating_project_week_uq"
            ),
            models.UniqueConstraint(
                fields=["created_by", "idempotency_key"], name="operating_request_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(week_start__week_day=6), name="operating_week_starts_friday"
            ),
        ]
        permissions = [
            ("view_operating_reports", "查看经营周报"),
            ("submit_operating_reports", "填写经营周报"),
            ("comment_operating_reports", "PMO批注经营周报"),
            ("view_operating_finance", "财务查看全部经营数据"),
            ("manage_operating_sources", "维护经营计算来源与公司日历"),
            ("view_cash_journal", "查看财务日记账"),
            ("manage_cash_journal", "维护财务日记账"),
            ("create_cash_entry", "登记财务日记账"),
            ("allocate_cash_entry", "分配财务日记账关联"),
            ("manage_operating_external_rates", "维护外部人员费率"),
            ("manage_operating_month_days", "维护项目包月计费天数"),
        ]

    def __str__(self):
        return f"OperatingWeeklyReport:{self.pk}"


class OperatingReportEvent(models.Model):
    report = models.ForeignKey(
        OperatingWeeklyReport, on_delete=models.PROTECT, related_name="events"
    )
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    action = models.CharField(max_length=32)
    version = models.PositiveIntegerField()
    comment_version = models.PositiveIntegerField()
    changed_fields = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "annotation_operating_report_event"
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"OperatingReportEvent:{self.pk}"


class OperatingReportCalculationSnapshot(models.Model):
    report = models.ForeignKey(OperatingWeeklyReport, on_delete=models.PROTECT)
    calculation_version = models.PositiveIntegerField()
    result = models.JSONField(default=dict)
    computed_at = models.DateTimeField(null=True, blank=True)
    archived_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "annotation_operating_report_calculation_snapshot"
        constraints = [
            models.UniqueConstraint(
                fields=["report", "calculation_version"], name="operating_report_calc_snapshot_uq"
            )
        ]

    def __str__(self):
        return f"OperatingReportCalculationSnapshot:{self.pk}"
