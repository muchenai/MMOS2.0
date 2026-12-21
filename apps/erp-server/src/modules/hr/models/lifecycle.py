"""所属模块数据；历史 JSON 骨架仅保留存量结构，不代表业务实现完成。"""

from django.db import models


class PersonLifecycleHistory(models.Model):
    id = models.BigAutoField(primary_key=True)
    person = models.ForeignKey("hr.Person", null=True, blank=True, on_delete=models.PROTECT)
    change = models.ForeignKey(
        "hr.PersonnelChange", null=True, blank=True, on_delete=models.PROTECT
    )
    before_employment_status = models.CharField(max_length=16, null=True, blank=True)
    after_employment_status = models.CharField(max_length=16, null=True, blank=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "person_lifecycle_history"

    def __str__(self):
        return f"PersonLifecycleHistory:{self.pk}"


class EmploymentContract(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    next_followup_at = models.DateTimeField(null=True, blank=True, editable=False)
    render_mode = models.CharField(max_length=24, blank=True, default="")
    template_version = models.ForeignKey(
        "hr.ContractTemplateVersion",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="employment_contracts",
    )
    dispatch_rule = models.ForeignKey(
        "hr.ContractDispatchRule",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="employment_contracts",
    )
    dispatch_batch = models.ForeignKey(
        "hr.ContractDispatchBatch",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="contracts",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "employment_contract"
        permissions = [
            ("view_employmentcontract_original", "查看人员合同原件及其敏感内容"),
            ("export_employmentcontracts", "导出人员合同原件"),
        ]
        indexes = [
            models.Index(fields=["status"], name="hr_contract_status_idx"),
        ]

    def __str__(self):
        return f"EmploymentContract:{self.pk}"


class PersonnelChange(models.Model):
    id = models.BigAutoField(primary_key=True)
    source_event = models.ForeignKey(
        "integration.IntegrationInboxEvent", null=True, blank=True, on_delete=models.PROTECT
    )
    approval_evidence = models.ForeignKey(
        "integration.ApprovalEvidence", null=True, blank=True, on_delete=models.PROTECT
    )
    source_key = models.CharField(max_length=64, null=True, blank=True, unique=True)
    company = models.ForeignKey(
        "organization.Organization", null=True, blank=True, on_delete=models.PROTECT
    )
    change_type = models.CharField(max_length=32, null=True, blank=True)
    effective_at = models.DateTimeField(null=True, blank=True)
    access_cutoff_at = models.DateTimeField(null=True, blank=True)
    expected_version = models.PositiveIntegerField(null=True, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=64, blank=True, default="")
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    # 旧 JSON 异动保留 NULL；手工任职的新记录使用结构化幂等键及结果外键。
    person = models.ForeignKey(
        "hr.Person",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="personnel_changes",
    )
    assignment = models.ForeignKey(
        "hr.EmploymentAssignment",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="change_receipts",
    )
    idempotency_key = models.CharField(max_length=128, null=True, blank=True)
    request_digest = models.CharField(max_length=64, blank=True, default="")
    result_version = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "personnel_change"
        indexes = [
            models.Index(fields=["status", "effective_at"], name="hr_change_due_idx"),
            models.Index(fields=["person", "access_cutoff_at"], name="hr_change_access_cutoff_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(source_key__isnull=True)
                | models.Q(
                    source_event__isnull=False,
                    approval_evidence__isnull=False,
                    person__isnull=False,
                    company__isnull=False,
                    effective_at__isnull=False,
                    expected_version__isnull=False,
                    change_type__in=[
                        "PROBATION_CONVERSION",
                        "RESIGNATION",
                        "POSITION_TRANSFER",
                        "WORK_LOCATION_CHANGE",
                    ],
                    change_type__isnull=False,
                    status__in=[
                        "WAITING",
                        "APPLIED",
                        "REVIEW_REQUIRED",
                        "CONFLICT",
                        "CANCELED",
                        "COMPENSATION_REQUIRED",
                    ],
                ),
                name="hr_approval_change_source_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(access_cutoff_at__isnull=True)
                | models.Q(
                    source_key__isnull=False,
                    change_type="RESIGNATION",
                    effective_at=models.F("access_cutoff_at"),
                ),
                name="hr_approval_access_cutoff_valid",
            ),
            models.UniqueConstraint(
                fields=["person", "idempotency_key"], name="hr_person_change_request_unique"
            ),
        ]

    def __str__(self):
        return f"PersonnelChange:{self.pk}"


class ProbationConversion(models.Model):
    id = models.BigAutoField(primary_key=True)
    person = models.ForeignKey("hr.Person", null=True, blank=True, on_delete=models.PROTECT)
    change = models.OneToOneField(
        "hr.PersonnelChange", null=True, blank=True, on_delete=models.PROTECT
    )
    conversion_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "probation_conversion"

    def __str__(self):
        return f"ProbationConversion:{self.pk}"


class SalaryAdjustment(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "salary_adjustment"

    def __str__(self):
        return f"SalaryAdjustment:{self.pk}"


class ContractRenewal(models.Model):
    id = models.BigAutoField(primary_key=True)
    discovery_key = models.CharField(max_length=128, null=True, blank=True, unique=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "contract_renewal"

    def __str__(self):
        return f"ContractRenewal:{self.pk}"


class PromotionTransfer(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "promotion_transfer"

    def __str__(self):
        return f"PromotionTransfer:{self.pk}"


class IdentityChange(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "identity_change"

    def __str__(self):
        return f"IdentityChange:{self.pk}"


class Resignation(models.Model):
    id = models.BigAutoField(primary_key=True)
    person = models.ForeignKey("hr.Person", null=True, blank=True, on_delete=models.PROTECT)
    change = models.OneToOneField(
        "hr.PersonnelChange", null=True, blank=True, on_delete=models.PROTECT
    )
    last_working_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "resignation"

    def __str__(self):
        return f"Resignation:{self.pk}"


class AvailableTalent(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "available_talent"

    def __str__(self):
        return f"AvailableTalent:{self.pk}"
