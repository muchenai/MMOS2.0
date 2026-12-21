"""MMOS 2.18.0 闭环 C：实习留任草稿与纯兼职例外项目经理提报模型。"""

from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.db import models


class InternRetentionContractDraft(models.Model):
    """实习留任转正式合同草稿（含 65.25 天有效出勤抵扣试用期与人事核定薪资）。"""

    class AttendanceSource(models.TextChoices):
        PAYROLL_FUSION = "PAYROLL_FUSION", "薪资双线考勤融合"
        RETENTION_LEDGER = "RETENTION_LEDGER", "稳岗累计出勤台账"
        MANUAL_IMPORT = "MANUAL_IMPORT", "人工核定导入"

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "待人事核定"
        READY = "READY", "已核定待发单"
        DISPATCHED = "DISPATCHED", "已转批量发单"
        CANCELLED = "CANCELLED", "已取消"

    id = models.BigAutoField(primary_key=True)
    person = models.ForeignKey(
        "hr.Person",
        on_delete=models.PROTECT,
        related_name="intern_retention_contract_drafts",
    )
    approval_instance_key = models.CharField(max_length=128)
    source_intern_contract = models.ForeignKey(
        "hr.EmploymentContract",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    target_company = models.ForeignKey(
        "organization.Organization",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    attendance_source = models.CharField(
        max_length=24,
        choices=AttendanceSource.choices,
        default=AttendanceSource.MANUAL_IMPORT,
    )
    attendance_period_start = models.DateField(null=True, blank=True)
    attendance_period_end = models.DateField(null=True, blank=True)
    attendance_period_key = models.CharField(max_length=128, blank=True, default="")
    # 严格不含加班时长；缺失时为 None，严禁按 0 出勤自动计算
    verified_effective_days = models.DecimalField(
        max_digits=8, decimal_places=2, null=True, blank=True
    )
    overtime_hours_excluded = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal("0.00")
    )
    deducted_months = models.DecimalField(max_digits=8, decimal_places=4, null=True, blank=True)
    suggested_probation_display = models.CharField(max_length=32, blank=True, default="")
    confirmed_probation_months = models.CharField(max_length=32, blank=True, default="")
    confirmed_regular_salary = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    confirmed_probation_salary = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    agreed_start_date = models.DateField(null=True, blank=True)
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )
    dispatch_batch = models.ForeignKey(
        "hr.ContractDispatchBatch",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="intern_retention_drafts",
    )
    dispatched_contract = models.ForeignKey(
        "hr.EmploymentContract",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    field_overrides = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "hr_intern_retention_contract_draft"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["person", "approval_instance_key"],
                name="hr_intern_ret_draft_person_appr_uq",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "updated_at"], name="hr_intern_ret_status_upd_idx"),
        ]
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"InternRetentionContractDraft:{self.pk}:{self.person_id}:{self.status}"


class PartTimeContractExceptionRequest(models.Model):
    """纯兼职例外签约提报单（项目经理在所辖项目内提报，仅人事审核并发单）。"""

    class PayUnit(models.TextChoices):
        DAILY = "DAILY", "日薪"
        HOURLY = "HOURLY", "时薪"
        MONTHLY = "MONTHLY", "月薪"

    class Status(models.TextChoices):
        PENDING_HR_REVIEW = "PENDING_HR_REVIEW", "待人事审核"
        APPROVED = "APPROVED", "已批准待发单"
        REJECTED = "REJECTED", "已驳回"
        DISPATCHED = "DISPATCHED", "已发起签约"

    id = models.BigAutoField(primary_key=True)
    project = models.ForeignKey(
        "annotation.Project",
        on_delete=models.PROTECT,
        related_name="part_time_contract_exception_requests",
    )
    external_subject = models.ForeignKey(
        "annotation.ExternalWorkSubject",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="part_time_contract_exception_requests",
    )
    signer_name = models.CharField(max_length=128)
    signer_identifier = models.CharField(max_length=128, db_index=True)
    signer_mobile = models.CharField(max_length=32, blank=True, default="")
    signer_id_number = models.CharField(max_length=64, blank=True, default="")
    signer_address = models.CharField(max_length=255, blank=True, default="")
    company = models.ForeignKey(
        "organization.Organization",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    pay_unit = models.CharField(
        max_length=16,
        choices=PayUnit.choices,
        default=PayUnit.DAILY,
    )
    salary_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    reason = models.TextField(blank=True, default="")
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.PENDING_HR_REVIEW,
        db_index=True,
    )
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    review_note = models.CharField(max_length=500, blank=True, default="")
    dispatched_contract = models.ForeignKey(
        "hr.EmploymentContract",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "hr_part_time_exception_request"
        default_permissions = ()
        indexes = [
            models.Index(fields=["project", "status"], name="hr_pt_exc_proj_status_idx"),
            models.Index(fields=["signer_identifier", "status"], name="hr_pt_exc_ident_status_idx"),
        ]
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"PartTimeContractExceptionRequest:{self.pk}:{self.project_id}:{self.status}"
