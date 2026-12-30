"""所属模块数据；历史 JSON 骨架仅保留存量结构，不代表业务实现完成。"""

import uuid
from decimal import Decimal

from django.db import models


class SalaryProfile(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "salary_profile"

    def __str__(self):
        return f"SalaryProfile:{self.pk}"


class PayrollBatch(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_batch"
        permissions = [("view_monthly_salary_trial", "查看月薪只读试算")]

    def __str__(self):
        return f"PayrollBatch:{self.pk}"


class MonthlyPayrollDraft(models.Model):
    """封口考勤之上的算薪草稿。考勤封口并不等于工资锁账。"""

    class State(models.TextChoices):
        COLLECTING = "COLLECTING", "采集预检"
        CALCULATED = "CALCULATED", "试算核对"
        LOCKED = "LOCKED", "锁定归档"

    cycle = models.OneToOneField("payroll.PayrollAttendanceCycle", on_delete=models.PROTECT)
    state = models.CharField(max_length=12, choices=State.choices, default=State.COLLECTING)
    revision = models.PositiveIntegerField(default=0)

    class Meta:
        default_permissions = ()
        permissions = [
            ("manage_monthly_salary_adjustments", "维护月薪手工调整"),
            ("manage_statutory_imports", "预检与复核薪税导入"),
            ("confirm_statutory_imports", "确认薪税导入入账"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(state__in=("COLLECTING", "CALCULATED", "LOCKED")),
                name="payroll_draft_valid_state",
            )
        ]

    def __str__(self):
        return f"MonthlyPayrollDraft:{self.pk}"


class MonthlySalaryAdjustment(models.Model):
    """每次核对均新增修订，不覆盖旧值；按真实员工关联，不按姓名匹配。"""

    draft = models.ForeignKey(MonthlyPayrollDraft, on_delete=models.PROTECT)
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    version = models.PositiveIntegerField()
    standby = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    severance = models.DecimalField(max_digits=14, decimal_places=2)
    arrears = models.DecimalField(max_digits=14, decimal_places=2)
    taxable_arrears = models.DecimalField(max_digits=14, decimal_places=2)
    deduction = models.DecimalField(max_digits=14, decimal_places=2)
    reason = models.CharField(max_length=500)
    approval_ref = models.CharField(max_length=128, blank=True)
    arrears_formula = models.CharField(max_length=200, blank=True)
    taxable_arrears_formula = models.CharField(max_length=200, blank=True)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    idempotency_key = models.UUIDField()
    request_digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=("draft", "person", "version"), name="payroll_adj_person_version"
            ),
            models.UniqueConstraint(
                fields=("actor", "idempotency_key"), name="payroll_adj_actor_key"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    version__gte=1,
                    severance__gte=0,
                    arrears__gte=0,
                    taxable_arrears__gte=0,
                    deduction__lte=0,
                )
                & (models.Q(standby__isnull=True) | models.Q(standby__gte=0)),
                name="payroll_adj_values_valid",
            ),
        ]

    def __str__(self):
        return f"MonthlySalaryAdjustment:{self.pk}:v{self.version}"


class PayrollResult(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_result"

    def __str__(self):
        return f"PayrollResult:{self.pk}"


class PayrollResultItem(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_result_item"

    def __str__(self):
        return f"PayrollResultItem:{self.pk}"


class PayrollStatement(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_statement"

    def __str__(self):
        return f"PayrollStatement:{self.pk}"


class PositionCost(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "position_cost"

    def __str__(self):
        return f"PositionCost:{self.pk}"


class PositionCostHistory(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "position_cost_history"

    def __str__(self):
        return f"PositionCostHistory:{self.pk}"


class PositionCostVersion(models.Model):
    """Position schedule retaining imported names and logically deleted history."""

    position = models.ForeignKey(
        "organization.Position",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cost_versions",
    )
    position_name = models.CharField(max_length=128)
    effective_month = models.DateField()
    daily_cost = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    source_reference = models.CharField(max_length=255, blank=True)
    version = models.PositiveIntegerField(default=1)
    deleted_at = models.DateTimeField(null=True, blank=True)
    change_kind = models.CharField(max_length=32, default="LEGACY")
    change_reference = models.UUIDField(null=True, blank=True)
    restores = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="restoration_versions",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_position_cost_version"
        permissions = [
            ("view_position_costs", "查看完整职位成本"),
            ("view_current_position_costs", "查看当月职位成本摘要"),
            ("create_position_costs", "新增职位成本"),
            ("change_position_costs", "修改职位成本"),
            ("delete_position_costs", "删除职位成本"),
            ("import_position_costs", "导入职位成本"),
            ("retry_position_cost_recalculation", "重试职位成本重算"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["position_name", "effective_month"],
                condition=models.Q(position__isnull=True, deleted_at__isnull=True),
                name="payroll_cost_unmapped_month_uq",
            ),
            models.UniqueConstraint(
                fields=["position", "effective_month"],
                condition=models.Q(position__isnull=False, deleted_at__isnull=True),
                name="payroll_cost_position_month_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(effective_month__day=1), name="payroll_cost_month_first"
            ),
            models.CheckConstraint(
                condition=models.Q(daily_cost__isnull=True) | models.Q(daily_cost__gte=0),
                name="payroll_cost_nonnegative",
            ),
        ]

    def __str__(self):
        return f"PositionCostVersion:{self.pk}"


class PositionCostBatchRequest(models.Model):
    """A completed, actor-bound operation receipt, including failed position groups."""

    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    key = models.UUIDField()
    payload_digest = models.CharField(max_length=64)
    result = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "key"], name="payroll_cost_request_actor_key_uq"
            )
        ]

    def __str__(self):
        return f"PositionCostBatchRequest:{self.pk}"


class PositionCostChange(models.Model):
    """Dedicated sensitive history and durable handoff to the recalculation consumer."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    position = models.ForeignKey("organization.Position", on_delete=models.PROTECT)
    company = models.ForeignKey("organization.Organization", on_delete=models.PROTECT)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    request = models.ForeignKey(PositionCostBatchRequest, on_delete=models.PROTECT)
    commands = models.JSONField()
    before = models.JSONField()
    after = models.JSONField()
    intervals = models.JSONField()
    before_version = models.CharField(max_length=64)
    after_version = models.CharField(max_length=64)
    recalculation_status = models.CharField(max_length=32, default="PENDING")
    recalculation_generation = models.PositiveIntegerField(default=1)
    recalculation_summary = models.JSONField(default=dict, blank=True)
    recalculation_error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()

    def __str__(self):
        return f"PositionCostChange:{self.pk}"


class PositionCostMappingRequest(models.Model):
    generation = models.PositiveIntegerField(default=1)
    digest = models.CharField(max_length=64, unique=True)
    status = models.CharField(max_length=16, default="PENDING")
    attempts = models.PositiveSmallIntegerField(default=0)
    error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class PositionCostMappingTarget(models.Model):
    request = models.ForeignKey(
        PositionCostMappingRequest, on_delete=models.PROTECT, related_name="targets"
    )
    position = models.ForeignKey("organization.Position", on_delete=models.PROTECT)
    company = models.ForeignKey("organization.Organization", on_delete=models.PROTECT)
    month = models.DateField()
    end = models.DateField(null=True, blank=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["request", "position", "month"], name="payroll_cost_mapping_target_uq"
            )
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class PositionCostImportArchive(models.Model):
    """Immutable source evidence and actor-bound submitted import receipts."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    company = models.ForeignKey(
        "organization.Organization", null=True, blank=True, on_delete=models.PROTECT
    )
    source_archive = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="submitted_attempts"
    )
    original_file = models.ForeignKey(
        "integration.FileObject",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="position_cost_original_archives",
    )
    submitted_file = models.ForeignKey(
        "integration.FileObject",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="position_cost_submitted_archives",
    )
    content_checksum = models.CharField(max_length=64)
    preview_digest = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=16, default="PENDING")
    result = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["SOURCE", "PENDING", "STORED", "COMPLETED"]),
                name="payroll_import_archive_status",
            ),
            models.CheckConstraint(
                condition=~models.Q(status__in=["STORED", "COMPLETED"])
                | models.Q(submitted_file__isnull=False),
                name="payroll_import_archive_submitted",
            ),
        ]

    def __str__(self):
        return f"PositionCostImportArchive:{self.pk}"


class TrainingSubsidyPayable(models.Model):
    """One effective payable per candidate's confirmed training."""

    candidate = models.OneToOneField("hr.Candidate", on_delete=models.PROTECT)
    basis = models.CharField(max_length=24)
    days = models.DecimalField(max_digits=30, decimal_places=8)
    amount = models.DecimalField(max_digits=32, decimal_places=8)
    revisions = models.JSONField(default=list, blank=True)
    downstream_locked_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(days__gte=0),
                name="payroll_training_subsidy_days_range",
            ),
            models.CheckConstraint(
                condition=models.Q(amount=models.F("days") * 80),
                name="payroll_training_subsidy_amount",
            ),
        ]

    def __str__(self):
        return f"TrainingSubsidyPayable:{self.pk}"


class MonthlyCostLabelRate(models.Model):
    month = models.DateField()
    label = models.CharField(max_length=32)
    daily_rate = models.DecimalField(max_digits=12, decimal_places=2)
    reference_salary_lower = models.PositiveIntegerField(null=True, blank=True)
    reference_salary_upper = models.PositiveIntegerField(null=True, blank=True)
    description = models.CharField(max_length=255, blank=True)
    source_record_id = models.CharField(max_length=128, blank=True)
    manually_maintained = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        permissions = [("maintain_cost_grade_rates", "维护全局分级成本标准")]
        constraints = [
            models.UniqueConstraint(fields=["month", "label"], name="payroll_month_label_rate_uq"),
            models.CheckConstraint(
                condition=models.Q(daily_rate__gt=0), name="payroll_label_rate_positive"
            ),
        ]

    def __str__(self):
        return f"{self.month:%Y-%m} {self.label}"


class CostGradeRateChange(models.Model):
    """Finance-owned amount audit. The general operation log references this record by ID."""

    rate = models.ForeignKey(MonthlyCostLabelRate, on_delete=models.PROTECT)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    previous_month = models.DateField(null=True)
    previous_rate = models.DecimalField(max_digits=12, decimal_places=2, null=True)
    daily_rate = models.DecimalField(max_digits=12, decimal_places=2)
    recalculation_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()

    def __str__(self):
        return f"CostGradeRateChange:{self.pk}"


# ---------------------------------------------------------------------------
# MMOS 2.16.0 Phase 1 Loop 1 — Payroll Foundation Models
# ---------------------------------------------------------------------------


class PayrollEntity(models.Model):
    """独立公司发薪主体（严禁写入 organization.Organization 的单公司组织树）。"""

    id = models.BigAutoField(primary_key=True)
    code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=128, unique=True)
    taxpayer_id = models.CharField(max_length=64, blank=True)
    region_note = models.CharField(max_length=255, blank=True)
    is_enabled = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    updated_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_entity"
        default_permissions = ()
        permissions = [
            ("view_payroll_entities", "查看公司发薪主体"),
            ("manage_payroll_entities", "维护公司发薪主体"),
        ]
        indexes = [models.Index(fields=["is_enabled", "name"], name="payroll_entity_enabled_idx")]

    def __str__(self):
        return f"PayrollEntity:{self.code}:{self.name}"


class PayrollEntityChange(models.Model):
    """公司发薪主体不可变变更快照留痕。"""

    class Action(models.TextChoices):
        CREATE = "CREATE", "新增"
        UPDATE = "UPDATE", "编辑"
        ENABLE = "ENABLE", "启用"
        DISABLE = "DISABLE", "停用"

    id = models.BigAutoField(primary_key=True)
    entity = models.ForeignKey(PayrollEntity, on_delete=models.PROTECT, related_name="changes")
    action = models.CharField(max_length=16, choices=Action.choices)
    before_snapshot = models.JSONField(default=dict, blank=True)
    after_snapshot = models.JSONField(default=dict, blank=True)
    reason = models.CharField(max_length=500, blank=True)
    actor = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_entity_change"
        default_permissions = ()
        indexes = [
            models.Index(fields=["entity", "-created_at"], name="payroll_entity_chg_ent_idx")
        ]

    def __str__(self):
        return f"PayrollEntityChange:{self.pk}"


class PayrollPersonProfile(models.Model):
    """一人一主档的个人权威薪资档案；强制绑定 hr.Person，严禁按姓名匹配。"""

    class SalaryLine(models.TextChoices):
        PROJECT = "PROJECT", "项目线"
        FUNCTIONAL = "FUNCTIONAL", "职能线"

    class TaxType(models.TextChoices):
        WAGES_SALARIES = "WAGES_SALARIES", "工资薪金"
        CONTINUOUS_LABOR = "CONTINUOUS_LABOR", "连续劳务"
        NON_CONTINUOUS_LABOR = "NON_CONTINUOUS_LABOR", "非连续劳务"
        LABOR_REMUNERATION = "LABOR_REMUNERATION", "劳务报酬"
        INTERN_STIPEND = "INTERN_STIPEND", "实习劳务"

    id = models.BigAutoField(primary_key=True)
    person = models.OneToOneField(
        "hr.Person", on_delete=models.PROTECT, related_name="payroll_profile"
    )
    payroll_entity = models.ForeignKey(
        PayrollEntity, on_delete=models.PROTECT, related_name="profiles"
    )
    tax_type = models.CharField(
        max_length=32, choices=TaxType.choices, default=TaxType.WAGES_SALARIES
    )
    salary_line = models.CharField(max_length=16, choices=SalaryLine.choices)
    position_grade = models.CharField(max_length=64, blank=True)
    default_performance_plan = models.CharField(max_length=128, blank=True)
    is_probation = models.BooleanField(default=False)
    probation_ratio = models.DecimalField(max_digits=5, decimal_places=4, default=Decimal("0.8000"))
    probation_months = models.PositiveSmallIntegerField(null=True, blank=True)
    probation_end_date = models.DateField(null=True, blank=True)
    pm_guaranteed_performance = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    pm_guaranteed_until = models.DateField(null=True, blank=True)
    retention_subsidy_active = models.BooleanField(default=False)
    retention_subsidy_amount = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("500.00")
    )
    retention_subsidy_effective_month = models.DateField(null=True, blank=True)
    retention_subsidy_cancelled_month = models.DateField(null=True, blank=True)
    retention_subsidy_note = models.CharField(max_length=255, blank=True)
    current_cost_label = models.CharField(max_length=64, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    updated_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_person_profile"
        default_permissions = ()
        permissions = [
            ("view_salary_profiles", "查看个人薪资档案"),
            ("manage_salary_profiles", "维护个人薪资档案"),
            ("change_payroll_bank_card", "变更员工发薪卡"),
            ("manage_special_cost_plans", "维护特殊成本方案"),
            ("export_sensitive_payroll", "查看/导出薪资敏感明文"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(probation_ratio__gt=0, probation_ratio__lte=1),
                name="payroll_profile_probation_ratio_range",
            ),
            models.CheckConstraint(
                condition=models.Q(retention_subsidy_amount__gte=0),
                name="payroll_profile_retention_nonneg",
            ),
            models.CheckConstraint(
                condition=models.Q(pm_guaranteed_performance__isnull=True)
                | models.Q(pm_guaranteed_performance__gte=0),
                name="payroll_profile_pm_guarantee_nonneg",
            ),
        ]
        indexes = [
            models.Index(
                fields=["payroll_entity", "salary_line"], name="payroll_prof_ent_line_idx"
            ),
            models.Index(fields=["probation_end_date"], name="payroll_prof_prob_end_idx"),
        ]

    def __str__(self):
        return f"PayrollPersonProfile:{self.person_id}"


class PayrollProfileVersion(models.Model):
    """个人薪资档案不可变生效期版本；支持单段混合计薪（日薪+月薪）及同日冲突标记。"""

    class ChangeType(models.TextChoices):
        INITIAL = "INITIAL", "建档初始化"
        CONVERSION = "CONVERSION", "转正"
        INTERN_LOCATION_CHANGE = "INTERN_LOCATION_CHANGE", "实习生工作地点变更"
        TRANSFER = "TRANSFER", "调岗"
        PROMOTION = "PROMOTION", "晋升"
        INTERN_RETENTION = "INTERN_RETENTION", "实习留任"
        MANUAL_ADJUSTMENT = "MANUAL_ADJUSTMENT", "人工调薪/标准变更"

    class Status(models.TextChoices):
        EFFECTIVE = "EFFECTIVE", "已生效"
        CONFLICT_PENDING = "CONFLICT_PENDING", "同日冲突待核"
        SUPERSEDED = "SUPERSEDED", "已替代"

    class PayUnit(models.TextChoices):
        DAILY = "DAILY", "日薪"
        MONTHLY = "MONTHLY", "月薪"

    id = models.BigAutoField(primary_key=True)
    profile = models.ForeignKey(
        PayrollPersonProfile, on_delete=models.PROTECT, related_name="versions"
    )
    version_no = models.PositiveIntegerField()
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    change_type = models.CharField(max_length=32, choices=ChangeType.choices)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.EFFECTIVE)
    conflict_group_date = models.DateField(null=True, blank=True)
    sort_order = models.PositiveIntegerField(default=1)
    payroll_entity = models.ForeignKey(
        PayrollEntity, on_delete=models.PROTECT, related_name="profile_versions"
    )
    # 仅显式换主体时更新，普通调薪沿用旧日期。存量版本沿用原有生效日口径。
    entity_effective_from = models.DateField(null=True, blank=True)
    payroll_entity_name_snapshot = models.CharField(max_length=128, blank=True)
    tax_type = models.CharField(
        max_length=32,
        choices=PayrollPersonProfile.TaxType.choices,
        default=PayrollPersonProfile.TaxType.WAGES_SALARIES,
    )
    salary_line = models.CharField(max_length=16, choices=PayrollPersonProfile.SalaryLine.choices)
    p_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    p_unit = models.CharField(max_length=16, choices=PayUnit.choices, default=PayUnit.MONTHLY)
    a_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    a_unit = models.CharField(max_length=16, choices=PayUnit.choices, default=PayUnit.MONTHLY)
    m_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    m_unit = models.CharField(max_length=16, choices=PayUnit.choices, default=PayUnit.MONTHLY)
    is_probation = models.BooleanField(default=False)
    probation_ratio = models.DecimalField(max_digits=5, decimal_places=4, default=Decimal("0.8000"))
    probation_months = models.PositiveSmallIntegerField(null=True, blank=True)
    probation_end_date = models.DateField(null=True, blank=True)
    intern_probation_offset_days = models.PositiveSmallIntegerField(default=0)
    position_grade = models.CharField(max_length=64, blank=True)
    default_performance_plan = models.CharField(max_length=128, blank=True)
    pm_guaranteed_performance = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    pm_guaranteed_until = models.DateField(null=True, blank=True)
    approval_ref = models.CharField(max_length=128, blank=True)
    reason = models.CharField(max_length=500, blank=True)
    cost_label_snapshot = models.CharField(max_length=64, blank=True)
    specialist_m_nonzero = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_profile_version"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["profile", "version_no"], name="payroll_prof_ver_no_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(p_amount__gte=0, a_amount__gte=0, m_amount__gte=0),
                name="payroll_prof_ver_pam_nonneg",
            ),
            models.CheckConstraint(
                condition=models.Q(probation_ratio__gt=0, probation_ratio__lte=1),
                name="payroll_prof_ver_prob_ratio_range",
            ),
            models.CheckConstraint(
                condition=models.Q(effective_to__isnull=True)
                | models.Q(effective_to__gte=models.F("effective_from")),
                name="payroll_prof_ver_date_order",
            ),
        ]
        indexes = [
            models.Index(
                fields=["profile", "effective_from", "sort_order"],
                name="payroll_prof_ver_eff_idx",
            ),
            models.Index(
                fields=["profile", "status", "conflict_group_date"],
                name="payroll_prof_ver_conflict_idx",
            ),
        ]

    def __str__(self):
        return f"PayrollProfileVersion:{self.profile_id}:v{self.version_no}"


class PayrollLineSegment(models.Model):
    """薪资线路生效期分段（支持月中跨线切换）。"""

    id = models.BigAutoField(primary_key=True)
    profile = models.ForeignKey(
        PayrollPersonProfile, on_delete=models.PROTECT, related_name="line_segments"
    )
    salary_line = models.CharField(max_length=16, choices=PayrollPersonProfile.SalaryLine.choices)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    source_version = models.ForeignKey(
        PayrollProfileVersion,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="line_segments",
    )
    reason = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_line_segment"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(effective_to__isnull=True)
                | models.Q(effective_to__gte=models.F("effective_from")),
                name="payroll_line_seg_date_order",
            ),
        ]
        indexes = [
            models.Index(fields=["profile", "effective_from"], name="payroll_line_seg_eff_idx")
        ]

    def __str__(self):
        return f"PayrollLineSegment:{self.profile_id}:{self.salary_line}:{self.effective_from}"


class PayrollPersonIdentity(models.Model):
    """员工身份证号密文存储（Fernet 密文 + HMAC 查重摘要 + 脱敏快照）。"""

    id = models.BigAutoField(primary_key=True)
    person = models.OneToOneField(
        "hr.Person", on_delete=models.PROTECT, related_name="payroll_identity"
    )
    id_number_ciphertext = models.TextField()
    id_number_key_version = models.CharField(max_length=64)
    id_number_digest = models.CharField(max_length=64, db_index=True)
    id_number_masked = models.CharField(max_length=32)
    updated_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_person_identity"
        default_permissions = ()

    def __str__(self):
        return f"PayrollPersonIdentity:{self.person_id}"


class PayrollCardChangeLog(models.Model):
    """员工唯一发薪卡初始化与原子切换不可变日志。"""

    class Action(models.TextChoices):
        AUTO_INIT = "AUTO_INIT", "自动初始化"
        SWITCH = "SWITCH", "人工切换"

    class Entrypoint(models.TextChoices):
        AUTO_INIT = "AUTO_INIT", "自动初始化"
        PAYROLL_PROFILE = "PAYROLL_PROFILE", "个人薪资档案"
        PERSON_BANK_TAB = "PERSON_BANK_TAB", "人员主库银行资料"

    id = models.BigAutoField(primary_key=True)
    person = models.ForeignKey(
        "hr.Person", on_delete=models.PROTECT, related_name="payroll_card_changes"
    )
    action = models.CharField(max_length=24, choices=Action.choices, default=Action.SWITCH)
    from_account_id = models.BigIntegerField(null=True, blank=True)
    from_bank_name = models.CharField(max_length=200, blank=True)
    from_last4 = models.CharField(max_length=4, blank=True)
    to_account_id = models.BigIntegerField()
    to_bank_name = models.CharField(max_length=200, blank=True)
    to_last4 = models.CharField(max_length=4, blank=True)
    effective_at = models.DateTimeField()
    reason = models.CharField(max_length=500)
    approval_ref = models.CharField(max_length=128, blank=True)
    entrypoint = models.CharField(
        max_length=32, choices=Entrypoint.choices, default=Entrypoint.PAYROLL_PROFILE
    )
    actor = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_card_change_log"
        default_permissions = ()
        indexes = [
            models.Index(fields=["person", "-effective_at"], name="payroll_card_chg_person_idx")
        ]

    def __str__(self):
        return f"PayrollCardChangeLog:{self.person_id}:{self.pk}"


class PayrollSpecialCostPlan(models.Model):
    """特殊成本方案标签（如魔鬼训练营第1/2/3月阶梯成本），有效期内优先于常规自动定级。"""

    id = models.BigAutoField(primary_key=True)
    person = models.ForeignKey(
        "hr.Person", on_delete=models.PROTECT, related_name="special_cost_plans"
    )
    plan_name = models.CharField(max_length=128)
    label = models.CharField(max_length=64)
    daily_rate = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    effective_from = models.DateField()
    effective_to = models.DateField()
    note = models.CharField(max_length=500, blank=True)
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    updated_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_special_cost_plan"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(effective_to__gte=models.F("effective_from")),
                name="payroll_special_cost_date_order",
            ),
            models.CheckConstraint(
                condition=models.Q(daily_rate__isnull=True) | models.Q(daily_rate__gt=0),
                name="payroll_special_cost_rate_pos",
            ),
        ]
        indexes = [
            models.Index(
                fields=["person", "is_active", "effective_from", "effective_to"],
                name="payroll_special_cost_eff_idx",
            )
        ]

    def __str__(self):
        return f"PayrollSpecialCostPlan:{self.person_id}:{self.label}"


class PayrollCostGradeLog(models.Model):
    """成本标签自动定级、调岗换档/取消、改版重评、特殊方案切换与人工纠错不可变留痕。"""

    class SourceMode(models.TextChoices):
        AUTO_STANDARD = "AUTO_STANDARD", "薪资变动自动定级"
        SPECIAL_PLAN = "SPECIAL_PLAN", "特殊方案启用"
        SPECIAL_PLAN_EXPIRED = "SPECIAL_PLAN_EXPIRED", "特殊方案到期回退"
        TRANSFER_INTERNAL = "TRANSFER_INTERNAL", "交付内调岗换档"
        TRANSFER_INTO_DELIVERY = "TRANSFER_INTO_DELIVERY", "职能转入交付定级"
        TRANSFER_OUT_FUNCTIONAL = "TRANSFER_OUT_FUNCTIONAL", "转出职能取消"
        RULE_REEVALUATION = "RULE_REEVALUATION", "规则改版批量重评"
        MANUAL_OVERRIDE = "MANUAL_OVERRIDE", "人工补填/纠错"
        HISTORICAL_IMPORT = "HISTORICAL_IMPORT", "历史导入"
        LOCATION_CONFLICT = "LOCATION_CONFLICT", "实习生岗位与地点冲突待核"

    id = models.BigAutoField(primary_key=True)
    person = models.ForeignKey(
        "hr.Person", on_delete=models.PROTECT, related_name="payroll_cost_grade_logs"
    )
    trigger_version = models.ForeignKey(
        PayrollProfileVersion,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cost_grade_logs",
    )
    special_plan = models.ForeignKey(
        PayrollSpecialCostPlan,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cost_grade_logs",
    )
    reevaluation_batch = models.ForeignKey(
        "payroll.CostGradeReevaluationBatch",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="grade_logs",
    )
    assignment_id = models.BigIntegerField(null=True, blank=True)
    trigger_ref = models.CharField(max_length=128, blank=True, default="")
    before_label = models.CharField(max_length=64, blank=True)
    before_status = models.CharField(max_length=32, blank=True, default="")
    after_label = models.CharField(max_length=64, blank=True)
    after_status = models.CharField(max_length=32, blank=True, default="")
    source_mode = models.CharField(max_length=32, choices=SourceMode.choices)
    effective_month = models.DateField()
    specialist_m_nonzero = models.BooleanField(default=False)
    location_conflict = models.BooleanField(default=False)
    metadata = models.JSONField(default=dict, blank=True)
    reason = models.CharField(max_length=500, blank=True)
    actor = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_cost_grade_log"
        default_permissions = ()
        indexes = [
            models.Index(fields=["person", "-created_at"], name="payroll_cost_grade_person_idx")
        ]

    def __str__(self):
        return f"PayrollCostGradeLog:{self.person_id}:{self.before_label}->{self.after_label}"


class PayrollSensitiveAuditLog(models.Model):
    """薪资专属不可变敏感审计表（严禁向公共日志写入金额/卡号/证件号明文）。"""

    id = models.BigAutoField(primary_key=True)
    actor = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    person = models.ForeignKey(
        "hr.Person", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    action = models.CharField(max_length=64, db_index=True)
    object_type = models.CharField(max_length=64)
    object_id = models.CharField(max_length=64)
    reason = models.CharField(max_length=500, blank=True)
    export_sha256 = models.CharField(max_length=64, blank=True)
    detail_json = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_sensitive_audit_log"
        default_permissions = ()
        indexes = [
            models.Index(fields=["action", "-created_at"], name="payroll_sens_audit_act_idx"),
            models.Index(fields=["person", "-created_at"], name="payroll_sens_audit_per_idx"),
        ]

    def __str__(self):
        return f"PayrollSensitiveAuditLog:{self.action}:{self.pk}"


# ---------------------------------------------------------------------------
# MMOS 2.16.0 薪资体系一期 · 闭环三（双线考勤采集、新版 8 条预检与融合）
# ---------------------------------------------------------------------------


class PayrollAttendanceCycle(models.Model):
    """月度双线考勤预检、4 日初检基线与 8 日封口周期主档。"""

    class Status(models.TextChoices):
        COLLECTING = "COLLECTING", "采集中"
        EXCEPTIONS_PENDING = "EXCEPTIONS_PENDING", "异常待处理"
        CONFIRMING = "CONFIRMING", "确认复核中"
        SEALED = "SEALED", "已封口"

    id = models.BigAutoField(primary_key=True)
    month = models.DateField(unique=True)
    status = models.CharField(
        max_length=24, choices=Status.choices, default=Status.COLLECTING, db_index=True
    )
    required_work_days = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    calendar_missing_days = models.JSONField(default=list, blank=True)
    last_precheck_run_seq = models.PositiveIntegerField(default=0)
    last_precheck_at = models.DateTimeField(null=True, blank=True)
    last_precheck_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    blocking_issue_count = models.PositiveIntegerField(default=0)
    warning_issue_count = models.PositiveIntegerField(default=0)
    baseline_frozen_at = models.DateTimeField(null=True, blank=True)
    baseline_frozen_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    baseline_mode = models.CharField(max_length=16, blank=True, default="")
    baseline_snapshot = models.JSONField(default=dict, blank=True)
    sealed_at = models.DateTimeField(null=True, blank=True)
    sealed_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    fusion_generated_at = models.DateTimeField(null=True, blank=True)
    fusion_row_count = models.PositiveIntegerField(default=0)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_attendance_cycle"
        default_permissions = ()
        permissions = [
            ("view_attendance_fusion", "查看双线考勤预检与融合"),
            ("manage_attendance_fusion", "执行双线考勤预检、补导与封口"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(month__day=1),
                name="payroll_att_cycle_month_first",
            ),
            models.CheckConstraint(
                condition=models.Q(version__gte=1),
                name="payroll_att_cycle_version_pos",
            ),
        ]

    def __str__(self):
        return f"PayrollAttendanceCycle:{self.month.strftime('%Y-%m')}:{self.status}"


class PayrollAttendancePrecheckIssue(models.Model):
    """新版 8 条出勤校验、培训补贴错报拦截与到期转正卡滞预警明细。"""

    class RuleCode(models.TextChoices):
        RULE_1 = "RULE_1", "规则1：模板表头"
        RULE_2 = "RULE_2", "规则2：工号姓名一致"
        RULE_3 = "RULE_3", "规则3：项目编号必填"
        RULE_4 = "RULE_4", "规则4：出勤与培训备注"
        RULE_5 = "RULE_5", "规则5：提成激励审批"
        RULE_6 = "RULE_6", "规则6：隐藏行列扫描"
        RULE_7 = "RULE_7", "规则7：空/符号工号反查"
        RULE_8 = "RULE_8", "规则8：同名多工号核验"
        TRAINING_SUBSIDY_CONFLICT = "TRAINING_SUBSIDY_CONFLICT", "培训补贴防重发拦截"
        PROBATION_STALLED = "PROBATION_STALLED", "到期转正审批卡滞预警"

    class Severity(models.TextChoices):
        BLOCKING = "BLOCKING", "阻断异常"
        WARNING = "WARNING", "人工复核提醒"
        NORMAL = "NORMAL", "正常留痕"

    id = models.BigAutoField(primary_key=True)
    cycle = models.ForeignKey(
        PayrollAttendanceCycle, on_delete=models.CASCADE, related_name="precheck_issues"
    )
    run_seq = models.PositiveIntegerField(default=1)
    rule_code = models.CharField(max_length=32, choices=RuleCode.choices, db_index=True)
    severity = models.CharField(max_length=16, choices=Severity.choices, db_index=True)
    issue_type = models.CharField(max_length=64)
    owner_pm = models.ForeignKey(
        "hr.Person", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    owner_pm_name = models.CharField(max_length=128, blank=True, default="")
    person = models.ForeignKey(
        "hr.Person", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    project = models.ForeignKey(
        "annotation.Project", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    row_location = models.CharField(max_length=128, blank=True, default="")
    employee_no = models.CharField(max_length=64, blank=True, default="")
    employee_name = models.CharField(max_length=128, blank=True, default="")
    project_code = models.CharField(max_length=64, blank=True, default="")
    project_name = models.CharField(max_length=200, blank=True, default="")
    summary = models.CharField(max_length=500)
    details = models.JSONField(default=dict, blank=True)
    is_resolved = models.BooleanField(default=False)
    resolved_note = models.CharField(max_length=500, blank=True, default="")
    resolved_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_attendance_precheck_issue"
        default_permissions = ()
        indexes = [
            models.Index(
                fields=["cycle", "run_seq", "rule_code"],
                name="payroll_att_issue_cycle_idx",
            ),
            models.Index(
                fields=["cycle", "severity", "is_resolved"],
                name="payroll_att_issue_sev_idx",
            ),
        ]

    def __str__(self):
        return f"PayrollAttendancePrecheckIssue:{self.rule_code}:{self.issue_type}:{self.pk}"


class PayrollAttendancePushLog(models.Model):
    """异常分组与转正预警推送记录（保留收件人、状态与失败原因以支持补发）。"""

    class PushKind(models.TextChoices):
        PRECHECK_ISSUES = "PRECHECK_ISSUES", "预检异常汇总推送"
        PROBATION_WARNINGS = "PROBATION_WARNINGS", "到期转正卡滞预警推送"

    class Status(models.TextChoices):
        SENT = "SENT", "已推送"
        PARTIAL = "PARTIAL", "部分失败"
        FAILED = "FAILED", "推送失败"
        NO_RECIPIENTS = "NO_RECIPIENTS", "未找到目标角色人员"

    id = models.BigAutoField(primary_key=True)
    cycle = models.ForeignKey(
        PayrollAttendanceCycle, on_delete=models.CASCADE, related_name="push_logs"
    )
    push_kind = models.CharField(max_length=32, choices=PushKind.choices)
    target_role_name = models.CharField(max_length=128, default="人事运营与薪酬部负责人")
    recipient_count = models.PositiveIntegerField(default=0)
    issue_count = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=24, choices=Status.choices)
    recipients_snapshot = models.JSONField(default=list, blank=True)
    failure_reason = models.CharField(max_length=500, blank=True, default="")
    actor = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_attendance_push_log"
        default_permissions = ()
        indexes = [
            models.Index(fields=["cycle", "-created_at"], name="payroll_att_push_cycle_idx"),
        ]

    def __str__(self):
        return f"PayrollAttendancePushLog:{self.push_kind}:{self.status}:{self.pk}"


class PayrollAttendanceNotice(models.Model):
    """站内通知中心可查可已读的考勤预检与转正卡滞推送明细。"""

    id = models.BigAutoField(primary_key=True)
    push_log = models.ForeignKey(
        PayrollAttendancePushLog, on_delete=models.CASCADE, related_name="notices"
    )
    recipient = models.ForeignKey(
        "iam.User", on_delete=models.PROTECT, related_name="payroll_attendance_notices"
    )
    title = models.CharField(max_length=200)
    reason = models.CharField(max_length=500, blank=True, default="")
    severity = models.CharField(max_length=16, default="warning")
    target_url = models.CharField(max_length=255, blank=True, default="")
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_attendance_notice"
        default_permissions = ()
        indexes = [
            models.Index(
                fields=["recipient", "read_at", "-created_at"],
                name="payroll_att_notice_recip_idx",
            ),
        ]

    def __str__(self):
        return f"PayrollAttendanceNotice:{self.recipient_id}:{self.pk}"


class PayrollFunctionalAttendanceImport(models.Model):
    """职能线考勤按月重读版本与历史离职人员 Excel 补导批次记录。"""

    class SourceKind(models.TextChoices):
        RESIGNED_EXCEL_IMPORT = "RESIGNED_EXCEL_IMPORT", "历史离职考勤补导"
        FEISHU_MANUAL_REREAD = "FEISHU_MANUAL_REREAD", "飞书考勤手动重读"

    id = models.BigAutoField(primary_key=True)
    cycle = models.ForeignKey(
        PayrollAttendanceCycle, on_delete=models.CASCADE, related_name="functional_imports"
    )
    source_kind = models.CharField(max_length=32, choices=SourceKind.choices)
    filename = models.CharField(max_length=255, blank=True, default="")
    file_sha256 = models.CharField(max_length=64, blank=True, default="")
    row_count = models.PositiveIntegerField(default=0)
    matched_count = models.PositiveIntegerField(default=0)
    error_count = models.PositiveIntegerField(default=0)
    errors_json = models.JSONField(default=list, blank=True)
    version = models.PositiveIntegerField(default=1)
    note = models.CharField(max_length=500, blank=True, default="")
    actor = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_functional_attendance_import"
        default_permissions = ()
        indexes = [
            models.Index(fields=["cycle", "-created_at"], name="payroll_func_imp_cycle_idx"),
        ]

    def __str__(self):
        return f"PayrollFunctionalAttendanceImport:{self.source_kind}:v{self.version}"


class PayrollFunctionalAttendanceOverride(models.Model):
    """历史离职人员飞书考勤补导明细（解决上线前移出通讯录后 API 无法拉取问题）。"""

    id = models.BigAutoField(primary_key=True)
    cycle = models.ForeignKey(
        PayrollAttendanceCycle, on_delete=models.CASCADE, related_name="functional_overrides"
    )
    import_batch = models.ForeignKey(
        PayrollFunctionalAttendanceImport,
        on_delete=models.PROTECT,
        related_name="override_rows",
    )
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT, related_name="+")
    employee_no = models.CharField(max_length=64, blank=True, default="")
    person_name = models.CharField(max_length=128, blank=True, default="")
    workday_attendance_days = models.DecimalField(max_digits=8, decimal_places=3)
    overtime_hours = models.DecimalField(max_digits=10, decimal_places=3, default=Decimal("0.000"))
    leave_breakdown = models.JSONField(default=dict, blank=True)
    raw_snapshot = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_functional_attendance_override"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["cycle", "person"],
                name="payroll_func_override_cycle_person_uq",
            ),
        ]

    def __str__(self):
        return f"PayrollFunctionalAttendanceOverride:{self.cycle_id}:{self.person_id}"


class PayrollAttendanceFusionRow(models.Model):
    """双线自动融合标准考勤与项目奖励底表（按月每人一行，供只读导出及下游单向消费）。"""

    class SalaryLineMode(models.TextChoices):
        PROJECT = "PROJECT", "项目线"
        FUNCTIONAL = "FUNCTIONAL", "职能线"
        MIXED_MID_MONTH = "MIXED_MID_MONTH", "月中跨线分段"

    class FunctionalSource(models.TextChoices):
        FEISHU_API = "FEISHU_API", "飞书考勤快照"
        RESIGNED_EXCEL_IMPORT = "RESIGNED_EXCEL_IMPORT", "历史离职补导"
        NONE = "NONE", "无职能考勤"

    id = models.BigAutoField(primary_key=True)
    cycle = models.ForeignKey(
        PayrollAttendanceCycle, on_delete=models.CASCADE, related_name="fusion_rows"
    )
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT, related_name="+")
    employee_no = models.CharField(max_length=64, blank=True, default="")
    person_name = models.CharField(max_length=128, blank=True, default="")
    employment_status = models.CharField(max_length=32, blank=True, default="")
    department_name = models.CharField(max_length=128, blank=True, default="")
    position_name = models.CharField(max_length=128, blank=True, default="")
    salary_line = models.CharField(
        max_length=24, choices=SalaryLineMode.choices, default=SalaryLineMode.PROJECT
    )
    line_segments_json = models.JSONField(default=list, blank=True)
    required_work_days = models.DecimalField(
        max_digits=8, decimal_places=3, default=Decimal("0.000")
    )
    project_attendance_days = models.DecimalField(
        max_digits=8, decimal_places=3, default=Decimal("0.000")
    )
    discarded_project_attendance_days = models.DecimalField(
        max_digits=8, decimal_places=3, default=Decimal("0.000")
    )
    feishu_workday_days = models.DecimalField(
        max_digits=8, decimal_places=3, default=Decimal("0.000")
    )
    feishu_overtime_hours = models.DecimalField(
        max_digits=10, decimal_places=3, default=Decimal("0.000")
    )
    converted_overtime_days = models.DecimalField(
        max_digits=10, decimal_places=4, default=Decimal("0.0000")
    )
    total_attendance_days = models.DecimalField(
        max_digits=10, decimal_places=4, default=Decimal("0.0000")
    )
    effective_overtime_days = models.DecimalField(
        max_digits=10, decimal_places=4, default=Decimal("0.0000")
    )
    leave_annual_days = models.DecimalField(
        max_digits=8, decimal_places=3, default=Decimal("0.000")
    )
    leave_comp_off_days = models.DecimalField(
        max_digits=8, decimal_places=3, default=Decimal("0.000")
    )
    leave_sick_days = models.DecimalField(max_digits=8, decimal_places=3, default=Decimal("0.000"))
    leave_personal_days = models.DecimalField(
        max_digits=8, decimal_places=3, default=Decimal("0.000")
    )
    leave_statutory_days = models.DecimalField(
        max_digits=8, decimal_places=3, default=Decimal("0.000")
    )
    leave_other_days = models.DecimalField(max_digits=8, decimal_places=3, default=Decimal("0.000"))
    project_performance_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    project_extra_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    cross_line_reward_retained = models.BooleanField(default=False)
    functional_source = models.CharField(
        max_length=32, choices=FunctionalSource.choices, default=FunctionalSource.NONE
    )
    project_details_json = models.JSONField(default=list, blank=True)
    feishu_details_json = models.JSONField(default=dict, blank=True)
    anomaly_flags_json = models.JSONField(default=list, blank=True)
    diff_status = models.CharField(max_length=16, default="UNCHANGED")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_attendance_fusion_row"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["cycle", "person"],
                name="payroll_att_fusion_cycle_person_uq",
            ),
        ]
        indexes = [
            models.Index(fields=["cycle", "salary_line"], name="payroll_att_fusion_line_idx"),
            models.Index(
                fields=["cycle", "cross_line_reward_retained"],
                name="payroll_att_fusion_xline_idx",
            ),
        ]

    def __str__(self):
        return f"PayrollAttendanceFusionRow:{self.cycle_id}:{self.person_id}:{self.salary_line}"


class PayrollStatutoryBatch(models.Model):
    """预检批不保存原始工作簿；固定工资月、费款月、封口和受信任配置的取证指纹。"""

    class Status(models.TextChoices):
        REVIEW = "REVIEW", "待确认"
        CONFIRMED = "CONFIRMED", "已确认"

    salary_month = models.DateField(db_index=True)
    fee_month = models.DateField()
    entity = models.ForeignKey(PayrollEntity, on_delete=models.PROTECT)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.REVIEW)
    version = models.PositiveIntegerField(default=1)
    config_digest = models.CharField(max_length=64)
    roster_digest = models.CharField(max_length=64)
    corrects_version = models.PositiveIntegerField(null=True)
    correction_draft_revision = models.PositiveIntegerField(null=True)
    issues = models.JSONField(default=list)
    staged_by = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    staged_at = models.DateTimeField(auto_now_add=True)
    confirmed_by = models.ForeignKey(
        "iam.User", null=True, on_delete=models.PROTECT, related_name="+"
    )
    confirmed_at = models.DateTimeField(null=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(salary_month__day=1, fee_month__day=1, version__gte=1),
                name="stat_batch_valid_months",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    status="REVIEW", confirmed_by__isnull=True, confirmed_at__isnull=True
                )
                | models.Q(
                    status="CONFIRMED", confirmed_by__isnull=False, confirmed_at__isnull=False
                ),
                name="stat_batch_confirmation_state",
            ),
        ]

    def __str__(self):
        return f"PayrollStatutoryBatch:{self.pk}:{self.status}"


class PayrollStatutoryFile(models.Model):
    batch = models.ForeignKey(PayrollStatutoryBatch, on_delete=models.PROTECT, related_name="files")
    index = models.PositiveSmallIntegerField()
    fingerprint = models.CharField(max_length=64)
    template = models.CharField(max_length=20, blank=True)
    issue = models.CharField(max_length=64, blank=True)
    claimed = models.BooleanField(default=False)
    reverified_from = models.ForeignKey(
        "self", null=True, on_delete=models.PROTECT, related_name="reverifications"
    )

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["batch", "index"], name="stat_file_batch_index"),
            models.UniqueConstraint(
                fields=["fingerprint"],
                condition=models.Q(claimed=True, reverified_from__isnull=True),
                name="stat_file_claim_once",
            ),
            models.UniqueConstraint(
                fields=["reverified_from"],
                condition=models.Q(claimed=True, reverified_from__isnull=False),
                name="stat_file_reverified_once",
            ),
        ]

    def __str__(self):
        return f"PayrollStatutoryFile:{self.pk}"


class PayrollStatutoryCandidate(models.Model):
    """只保存导入行实际引用的候选，以及财务复核所需的脱敏提示。"""

    batch = models.ForeignKey(PayrollStatutoryBatch, on_delete=models.PROTECT, related_name="hints")
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT, related_name="+")
    employee_no = models.CharField(max_length=64, blank=True)
    document_tail = models.CharField(max_length=4, blank=True)
    taxable_wage = models.DecimalField(max_digits=24, decimal_places=2, null=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["batch", "person"], name="stat_hint_batch_person")
        ]

    def __str__(self):
        return f"PayrollStatutoryCandidate:{self.pk}"


class PayrollStatutoryRow(models.Model):
    file = models.ForeignKey(PayrollStatutoryFile, on_delete=models.PROTECT, related_name="rows")
    number = models.PositiveIntegerField()
    original_issue = models.CharField(max_length=64, blank=True)
    issue = models.CharField(max_length=64, blank=True)
    person = models.ForeignKey("hr.Person", null=True, on_delete=models.PROTECT, related_name="+")
    candidate_ids = models.JSONField(default=list)
    selectable_ids = models.JSONField(default=list)
    income_project = models.CharField(max_length=128, blank=True)
    filing_hints = models.JSONField(default=dict)
    # 财务选定分项后才绑定版本。已认领文件的原行由 0025 不可变触发器保护。
    filing_version = models.ForeignKey(
        "payroll.TaxFilingVersion", null=True, on_delete=models.PROTECT, related_name="+"
    )
    filing_part_id = models.CharField(max_length=64, blank=True)
    filing_predecessor = models.OneToOneField(
        "self", null=True, on_delete=models.PROTECT, related_name="filing_successor"
    )
    sealed = models.BooleanField(default=False)
    merge_approved = models.BooleanField(default=False)
    reported_tax = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    reported_wage = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    reported_personal = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    reported_employer = models.DecimalField(max_digits=14, decimal_places=2, null=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["file", "number"], name="stat_row_file_number"),
            models.UniqueConstraint(
                fields=["filing_version", "filing_part_id"],
                condition=models.Q(filing_version__isnull=False, filing_predecessor__isnull=True),
                name="stat_filing_part_original",
            ),
        ]

    def __str__(self):
        return f"PayrollStatutoryRow:{self.pk}"


class PayrollStatutoryPosting(models.Model):
    """确认时按主体认领同人本类扣款；同主体防重，跨主体同归属月支持汇总抵扣。"""

    batch = models.ForeignKey(
        PayrollStatutoryBatch, on_delete=models.PROTECT, related_name="postings"
    )
    entity = models.ForeignKey(PayrollEntity, on_delete=models.PROTECT, related_name="+")
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT, related_name="+")
    salary_month = models.DateField()
    fee_month = models.DateField()
    kind = models.CharField(max_length=4, choices=[("TAX", "个税"), ("FUND", "公积金")])
    personal = models.DecimalField(max_digits=22, decimal_places=2)
    employer = models.DecimalField(max_digits=22, decimal_places=2, null=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["entity", "salary_month", "person", "kind"],
                name="stat_once_per_salary_month",
            ),
            models.UniqueConstraint(
                fields=["entity", "fee_month", "person", "kind"],
                name="stat_once_per_fee_month",
            ),
            models.CheckConstraint(
                condition=models.Q(kind="TAX", employer__isnull=True)
                | models.Q(kind="FUND", personal__gte=0, employer__isnull=False, employer__gte=0),
                name="stat_posting_known_amounts",
            ),
        ]

    def __str__(self):
        return f"PayrollStatutoryPosting:{self.pk}"

    def save(self, *args, **kwargs):
        if self.entity_id is None and self.batch_id is not None:
            self.entity_id = self.batch.entity_id
        return super().save(*args, **kwargs)


class PayrollStatutoryRequest(models.Model):
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    key_digest = models.CharField(max_length=64)
    payload_digest = models.CharField(max_length=64)
    action = models.CharField(max_length=24)
    batch = models.ForeignKey(
        PayrollStatutoryBatch, on_delete=models.PROTECT, related_name="requests"
    )
    reason_ciphertext = models.TextField(blank=True)
    reason_key_version = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["actor", "key_digest"], name="stat_request_actor_key")
        ]

    def __str__(self):
        return f"PayrollStatutoryRequest:{self.pk}:{self.action}"


# ---------------------------------------------------------------------------
# MMOS 2.16.0 薪资体系一期 · 闭环二（补贴资格台账与稳岗累计出勤引擎）
# ---------------------------------------------------------------------------


class PayrollSubsidyPolicyConfig(models.Model):
    """补贴标准与稳岗门槛配置（见习补贴 AP / 小语种通勤 AL / 稳岗补贴）。"""

    class PolicyKey(models.TextChoices):
        INTERNSHIP_SUBSIDY = "INTERNSHIP_SUBSIDY", "见习补贴（AP）"
        COMMUTE_SUBSIDY = "COMMUTE_SUBSIDY", "线下小语种通勤补贴（AL）"
        RETENTION_SUBSIDY = "RETENTION_SUBSIDY", "稳岗补贴"

    id = models.BigAutoField(primary_key=True)
    policy_key = models.CharField(max_length=32, choices=PolicyKey.choices, unique=True)
    monthly_amount = models.DecimalField(max_digits=12, decimal_places=2)
    threshold_days = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    valid_until_month = models.DateField(null=True, blank=True)
    effective_from_month = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=500, blank=True, default="")
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_subsidy_policy_config"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(monthly_amount__gte=0),
                name="payroll_sub_pol_amt_nonneg",
            ),
            models.CheckConstraint(
                condition=models.Q(threshold_days__isnull=True) | models.Q(threshold_days__gt=0),
                name="payroll_sub_pol_thr_pos",
            ),
            models.CheckConstraint(
                condition=models.Q(valid_until_month__isnull=True)
                | models.Q(valid_until_month__day=1),
                name="payroll_sub_pol_valid_first",
            ),
            models.CheckConstraint(
                condition=models.Q(effective_from_month__isnull=True)
                | models.Q(effective_from_month__day=1),
                name="payroll_sub_pol_eff_first",
            ),
        ]

    def __str__(self):
        return f"PayrollSubsidyPolicyConfig:{self.policy_key}:v{self.version}"


class PayrollSubsidyPolicyChangeLog(models.Model):
    """补贴标准与稳岗门槛调标不可变留痕。"""

    id = models.BigAutoField(primary_key=True)
    config = models.ForeignKey(
        PayrollSubsidyPolicyConfig, on_delete=models.PROTECT, related_name="changes"
    )
    before_snapshot = models.JSONField(default=dict, blank=True)
    after_snapshot = models.JSONField(default=dict, blank=True)
    reason = models.CharField(max_length=500, blank=True, default="")
    actor = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_subsidy_policy_change_log"
        default_permissions = ()
        indexes = [
            models.Index(fields=["config", "-created_at"], name="payroll_sub_pol_chg_idx"),
        ]

    def __str__(self):
        return f"PayrollSubsidyPolicyChangeLog:{self.config_id}:{self.pk}"


class PayrollSpecialSubsidyRecord(models.Model):
    """专项补贴台账（AK）：唯一来源为飞书「专项补贴/奖金申请通道」审批单据。"""

    class SubsidyKind(models.TextChoices):
        ONE_TIME = "ONE_TIME", "一次性奖金/补贴"
        RECURRING = "RECURRING", "周期性（每月）"

    class Status(models.TextChoices):
        PENDING_EFFECTIVE = "PENDING_EFFECTIVE", "待生效"
        ACTIVE = "ACTIVE", "发放中"
        EXPIRED_STOPPED = "EXPIRED_STOPPED", "已到期止付"
        RESIGNED_STOPPED = "RESIGNED_STOPPED", "离职自动止付"
        EXCLUDED_DISCONTINUED = "EXCLUDED_DISCONTINUED", "已停发类型排除"
        REVERTED_VOID = "REVERTED_VOID", "审批已撤销失效"
        UNMATCHED_PERSON = "UNMATCHED_PERSON", "人员未匹配"

    id = models.BigAutoField(primary_key=True)
    approval_code = models.CharField(max_length=128)
    instance_code = models.CharField(max_length=128, db_index=True)
    serial_number = models.CharField(max_length=128, blank=True, default="")
    detail_index = models.PositiveIntegerField(default=0)
    beneficiary_index = models.PositiveIntegerField(default=0)
    feishu_status = models.CharField(max_length=24, default="APPROVED")
    application_type = models.CharField(max_length=64, blank=True, default="")
    subsidy_kind = models.CharField(
        max_length=24, choices=SubsidyKind.choices, default=SubsidyKind.ONE_TIME
    )
    person = models.ForeignKey(
        "hr.Person",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="payroll_special_subsidies",
    )
    employee_no_snapshot = models.CharField(max_length=64, blank=True, default="")
    person_name_snapshot = models.CharField(max_length=128, blank=True, default="")
    beneficiary_open_id = models.CharField(max_length=128, blank=True, default="")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    first_payout_month = models.DateField(null=True, blank=True)
    last_payout_month = models.DateField(null=True, blank=True)
    reason = models.TextField(blank=True, default="")
    remark = models.CharField(max_length=500, blank=True, default="")
    attachments_json = models.JSONField(default=list, blank=True)
    status = models.CharField(
        max_length=32, choices=Status.choices, default=Status.ACTIVE, db_index=True
    )
    status_note = models.CharField(max_length=500, blank=True, default="")
    approved_at = models.DateTimeField(null=True, blank=True)
    synced_at = models.DateTimeField(auto_now=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_special_subsidy_record"
        default_permissions = ()
        permissions = [
            ("view_subsidy_ledgers", "查看补贴资格台账与稳岗累计"),
            ("manage_subsidy_ledgers", "维护补贴台账、导入与稳岗核算"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["instance_code", "detail_index", "beneficiary_index"],
                name="payroll_spec_sub_inst_row_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="payroll_spec_sub_amt_pos",
            ),
            models.CheckConstraint(
                condition=models.Q(first_payout_month__isnull=True)
                | models.Q(first_payout_month__day=1),
                name="payroll_spec_sub_first_m_day1",
            ),
            models.CheckConstraint(
                condition=models.Q(last_payout_month__isnull=True)
                | models.Q(last_payout_month__day=1),
                name="payroll_spec_sub_last_m_day1",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "first_payout_month"], name="payroll_spec_sub_st_m_idx"),
            models.Index(fields=["person", "status"], name="payroll_spec_sub_per_st_idx"),
        ]

    def __str__(self):
        return (
            f"PayrollSpecialSubsidyRecord:{self.instance_code}:"
            f"{self.detail_index}:{self.beneficiary_index}"
        )


class PayrollSpecialSubsidyMonthlyCheck(models.Model):
    """周期性专项补贴按月「本月是否领取」确认记录。"""

    id = models.BigAutoField(primary_key=True)
    record = models.ForeignKey(
        PayrollSpecialSubsidyRecord, on_delete=models.CASCADE, related_name="monthly_checks"
    )
    month = models.DateField()
    eligible_to_receive = models.BooleanField(default=True)
    note = models.CharField(max_length=500, blank=True, default="")
    confirmed_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_special_subsidy_monthly_check"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["record", "month"], name="payroll_spec_sub_chk_rec_m_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(month__day=1), name="payroll_spec_sub_chk_m_day1"
            ),
        ]

    def __str__(self):
        return f"PayrollSpecialSubsidyMonthlyCheck:{self.record_id}:{self.month:%Y-%m}"


class PayrollReferralBonusImportBatch(models.Model):
    """内推奖励招聘底表批量导入批次记录（错误行整批阻断）。"""

    class Status(models.TextChoices):
        SUCCEEDED = "SUCCEEDED", "导入成功"
        BLOCKED_ERRORS = "BLOCKED_ERRORS", "存在校验异常已整批阻断"

    id = models.BigAutoField(primary_key=True)
    month = models.DateField()
    filename = models.CharField(max_length=255, blank=True, default="")
    file_sha256 = models.CharField(max_length=64, blank=True, default="")
    row_count = models.PositiveIntegerField(default=0)
    imported_count = models.PositiveIntegerField(default=0)
    skipped_duplicate_count = models.PositiveIntegerField(default=0)
    error_count = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.SUCCEEDED)
    errors_json = models.JSONField(default=list, blank=True)
    note = models.CharField(max_length=500, blank=True, default="")
    actor = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_referral_bonus_import_batch"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=models.Q(month__day=1), name="payroll_ref_imp_m_day1"),
        ]
        indexes = [
            models.Index(fields=["month", "-created_at"], name="payroll_ref_imp_m_idx"),
        ]

    def __str__(self):
        return f"PayrollReferralBonusImportBatch:{self.month:%Y-%m}:{self.pk}"


class PayrollReferralBonusRecord(models.Model):
    """内推奖励独立子台账（与专项补贴 AK 彻底隔离）。"""

    class SourceKind(models.TextChoices):
        HR_MASTER_SYNC = "HR_MASTER_SYNC", "人员主库同步"
        EXCEL_IMPORT = "EXCEL_IMPORT", "招聘底表导入"
        MANUAL = "MANUAL", "手工登记"

    id = models.BigAutoField(primary_key=True)
    source_kind = models.CharField(
        max_length=24, choices=SourceKind.choices, default=SourceKind.EXCEL_IMPORT
    )
    import_batch = models.ForeignKey(
        PayrollReferralBonusImportBatch,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="records",
    )
    person = models.ForeignKey(
        "hr.Person", on_delete=models.PROTECT, related_name="payroll_referral_bonuses"
    )
    employee_no_snapshot = models.CharField(max_length=64, blank=True, default="")
    person_name_snapshot = models.CharField(max_length=128, blank=True, default="")
    payout_month = models.DateField()
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    source_key = models.CharField(max_length=128, blank=True, default="")
    dedup_key = models.CharField(max_length=64, unique=True)
    note = models.CharField(max_length=500, blank=True, default="")
    created_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_referral_bonus_record"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="payroll_ref_amt_pos"),
            models.CheckConstraint(
                condition=models.Q(payout_month__day=1), name="payroll_ref_payout_m_day1"
            ),
        ]
        indexes = [
            models.Index(fields=["payout_month", "person"], name="payroll_ref_m_per_idx"),
        ]

    def __str__(self):
        return f"PayrollReferralBonusRecord:{self.person_id}:{self.payout_month:%Y-%m}:{self.pk}"


class PayrollSubsidyAnomaly(models.Model):
    """补贴资格校验异常（如岗位含线下/小语种线下但工作地点为线上矛盾）。"""

    class AnomalyKind(models.TextChoices):
        COMMUTE_LOCATION_CONFLICT = "COMMUTE_LOCATION_CONFLICT", "小语种线下岗位与工作地点矛盾"
        OFFLINE_LOCATION_CONFLICT = "OFFLINE_LOCATION_CONFLICT", "线下岗位与工作地点矛盾"
        ONLINE_LOCATION_CONFLICT = "ONLINE_LOCATION_CONFLICT", "线上岗位与线下工作地点矛盾"
        SPECIAL_SUBSIDY_UNMATCHED = "SPECIAL_SUBSIDY_UNMATCHED", "专项补贴受益人未匹配主库"

    id = models.BigAutoField(primary_key=True)
    month = models.DateField()
    anomaly_kind = models.CharField(max_length=32, choices=AnomalyKind.choices, db_index=True)
    person = models.ForeignKey(
        "hr.Person", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    employee_no = models.CharField(max_length=64, blank=True, default="")
    person_name = models.CharField(max_length=128, blank=True, default="")
    position_name = models.CharField(max_length=128, blank=True, default="")
    work_location_name = models.CharField(max_length=128, blank=True, default="")
    summary = models.CharField(max_length=500)
    details = models.JSONField(default=dict, blank=True)
    dedup_key = models.CharField(max_length=128)
    is_resolved = models.BooleanField(default=False)
    resolved_note = models.CharField(max_length=500, blank=True, default="")
    resolved_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_subsidy_anomaly"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["month", "dedup_key"], name="payroll_sub_anom_m_key_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(month__day=1), name="payroll_sub_anom_m_day1"
            ),
        ]
        indexes = [
            models.Index(fields=["month", "is_resolved"], name="payroll_sub_anom_m_res_idx"),
        ]

    def __str__(self):
        return f"PayrollSubsidyAnomaly:{self.anomaly_kind}:{self.pk}"


class PayrollSubsidyPushLog(models.Model):
    """补贴资格矛盾异常推送记录。"""

    class Status(models.TextChoices):
        SENT = "SENT", "已推送"
        FAILED = "FAILED", "推送失败"
        NO_RECIPIENTS = "NO_RECIPIENTS", "未找到目标角色人员"

    id = models.BigAutoField(primary_key=True)
    month = models.DateField()
    target_role_name = models.CharField(max_length=128, default="人事运营与薪酬部负责人")
    recipient_count = models.PositiveIntegerField(default=0)
    anomaly_count = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=24, choices=Status.choices)
    recipients_snapshot = models.JSONField(default=list, blank=True)
    failure_reason = models.CharField(max_length=500, blank=True, default="")
    actor = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_subsidy_push_log"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=models.Q(month__day=1), name="payroll_sub_push_m_d1"),
        ]
        indexes = [
            models.Index(fields=["month", "-created_at"], name="payroll_sub_push_m_idx"),
        ]

    def __str__(self):
        return f"PayrollSubsidyPushLog:{self.month:%Y-%m}:{self.status}:{self.pk}"


class PayrollSubsidyNotice(models.Model):
    """站内通知中心可查可已读的补贴资格矛盾预警明细。"""

    id = models.BigAutoField(primary_key=True)
    push_log = models.ForeignKey(
        PayrollSubsidyPushLog, on_delete=models.CASCADE, related_name="notices"
    )
    recipient = models.ForeignKey(
        "iam.User", on_delete=models.PROTECT, related_name="payroll_subsidy_notices"
    )
    title = models.CharField(max_length=200)
    reason = models.CharField(max_length=500, blank=True, default="")
    severity = models.CharField(max_length=16, default="warning")
    target_url = models.CharField(max_length=255, blank=True, default="")
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_subsidy_notice"
        default_permissions = ()
        indexes = [
            models.Index(
                fields=["recipient", "read_at", "-created_at"],
                name="payroll_sub_notice_recip_idx",
            ),
        ]

    def __str__(self):
        return f"PayrollSubsidyNotice:{self.recipient_id}:{self.pk}"


class PayrollRetentionOpeningImportBatch(models.Model):
    """稳岗补贴期初历史累计出勤天数批量导入批次。"""

    class Status(models.TextChoices):
        SUCCEEDED = "SUCCEEDED", "导入成功"
        BLOCKED_ERRORS = "BLOCKED_ERRORS", "存在校验异常已整批阻断"

    id = models.BigAutoField(primary_key=True)
    cutoff_month = models.DateField()
    filename = models.CharField(max_length=255, blank=True, default="")
    file_sha256 = models.CharField(max_length=64, blank=True, default="")
    row_count = models.PositiveIntegerField(default=0)
    imported_count = models.PositiveIntegerField(default=0)
    error_count = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.SUCCEEDED)
    errors_json = models.JSONField(default=list, blank=True)
    note = models.CharField(max_length=500, blank=True, default="")
    actor = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_retention_opening_import_batch"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(cutoff_month__day=1), name="payroll_ret_open_cut_day1"
            ),
        ]
        indexes = [
            models.Index(fields=["-created_at"], name="payroll_ret_open_at_idx"),
        ]

    def __str__(self):
        return f"PayrollRetentionOpeningImportBatch:{self.cutoff_month:%Y-%m}:{self.pk}"


class PayrollRetentionTenure(models.Model):
    """日薪制实习生稳岗 50 天累计出勤任职段（支持转全职当月取消与离职再入职清零重算）。"""

    class Status(models.TextChoices):
        ACCUMULATING = "ACCUMULATING", "累计中"
        QUALIFIED_PENDING_NEXT_MONTH = "QUALIFIED_PENDING_NEXT_MONTH", "当月达标待次月入档"
        ACTIVE_IN_PROFILE = "ACTIVE_IN_PROFILE", "档案生效中"
        CANCELLED_CONVERSION = "CANCELLED_CONVERSION", "转全职当月取消"
        RESIGNED_RESET = "RESIGNED_RESET", "离职清零归档"

    id = models.BigAutoField(primary_key=True)
    person = models.ForeignKey(
        "hr.Person", on_delete=models.PROTECT, related_name="payroll_retention_tenures"
    )
    tenure_seq = models.PositiveIntegerField(default=1)
    status = models.CharField(
        max_length=32, choices=Status.choices, default=Status.ACCUMULATING, db_index=True
    )
    is_current = models.BooleanField(default=True)
    opening_days = models.DecimalField(max_digits=10, decimal_places=4, default=Decimal("0.0000"))
    opening_cutoff_month = models.DateField(null=True, blank=True)
    opening_import_batch = models.ForeignKey(
        PayrollRetentionOpeningImportBatch,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="tenures",
    )
    cumulative_days = models.DecimalField(
        max_digits=10, decimal_places=4, default=Decimal("0.0000")
    )
    threshold_days_snapshot = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal("50.00")
    )
    monthly_standard_amount = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("500.00")
    )
    qualified_month = models.DateField(null=True, blank=True)
    effective_month = models.DateField(null=True, blank=True)
    synced_to_profile_at = models.DateTimeField(null=True, blank=True)
    terminated_month = models.DateField(null=True, blank=True)
    termination_reason = models.CharField(max_length=500, blank=True, default="")
    hire_date_snapshot = models.DateField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_retention_tenure"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["person", "tenure_seq"], name="payroll_ret_tenure_seq_uq"
            ),
            models.UniqueConstraint(
                fields=["person"],
                condition=models.Q(is_current=True),
                name="payroll_ret_one_current_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(opening_days__gte=0, cumulative_days__gte=0),
                name="payroll_ret_days_nonneg",
            ),
            models.CheckConstraint(
                condition=models.Q(qualified_month__isnull=True) | models.Q(qualified_month__day=1),
                name="payroll_ret_qual_m_day1",
            ),
            models.CheckConstraint(
                condition=models.Q(effective_month__isnull=True) | models.Q(effective_month__day=1),
                name="payroll_ret_eff_m_day1",
            ),
            models.CheckConstraint(
                condition=models.Q(terminated_month__isnull=True)
                | models.Q(terminated_month__day=1),
                name="payroll_ret_term_m_day1",
            ),
        ]
        indexes = [
            models.Index(fields=["is_current", "status"], name="payroll_ret_cur_st_idx"),
            models.Index(fields=["effective_month", "status"], name="payroll_ret_eff_st_idx"),
        ]

    def __str__(self):
        return f"PayrollRetentionTenure:{self.person_id}:#{self.tenure_seq}:{self.status}"


class PayrollRetentionMonthlyLog(models.Model):
    """稳岗补贴按月累计出勤来源明细（支持按月下钻追溯，幂等防重复累加）。"""

    class SourceKind(models.TextChoices):
        OPENING_IMPORT = "OPENING_IMPORT", "期初历史累计导入"
        SEALED_FUSION = "SEALED_FUSION", "闭环三已封口融合底表"

    id = models.BigAutoField(primary_key=True)
    tenure = models.ForeignKey(
        PayrollRetentionTenure, on_delete=models.CASCADE, related_name="monthly_logs"
    )
    month = models.DateField()
    source_kind = models.CharField(
        max_length=24, choices=SourceKind.choices, default=SourceKind.SEALED_FUSION
    )
    salary_line = models.CharField(max_length=24, blank=True, default="")
    monthly_days = models.DecimalField(max_digits=10, decimal_places=4, default=Decimal("0.0000"))
    cumulative_before = models.DecimalField(
        max_digits=10, decimal_places=4, default=Decimal("0.0000")
    )
    cumulative_after = models.DecimalField(
        max_digits=10, decimal_places=4, default=Decimal("0.0000")
    )
    triggered_qualified = models.BooleanField(default=False)
    note = models.CharField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_retention_monthly_log"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["tenure", "month", "source_kind"], name="payroll_ret_log_t_m_s_uq"
            ),
            models.CheckConstraint(condition=models.Q(month__day=1), name="payroll_ret_log_m_day1"),
            models.CheckConstraint(
                condition=models.Q(monthly_days__gte=0), name="payroll_ret_log_days_nonneg"
            ),
        ]
        indexes = [
            models.Index(fields=["tenure", "month"], name="payroll_ret_log_t_m_idx"),
        ]

    def __str__(self):
        return f"PayrollRetentionMonthlyLog:{self.tenure_id}:{self.month:%Y-%m}"


# ===========================================================================
# 闭环五：财务提成导入、PM 历史亏损台账与 Offer 保底就高核算
# ===========================================================================


class PayrollCommissionBatch(models.Model):
    """财务《开票_含利润》汇总表月度导入批次（同月仅允许至多 1 条 ACTIVE 批次）。"""

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "当前生效"
        SUPERSEDED = "SUPERSEDED", "已归档替代"

    id = models.BigAutoField(primary_key=True)
    month = models.DateField()
    batch_version = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.ACTIVE)
    source_filename = models.CharField(max_length=255, blank=True, default="")
    source_sha256 = models.CharField(max_length=64, blank=True, default="")
    row_count = models.PositiveIntegerField(default=0)
    total_commission = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    loss_alert_count = models.PositiveIntegerField(default=0)
    note = models.CharField(max_length=500, blank=True, default="")
    imported_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_commission_batch"
        default_permissions = ()
        permissions = [
            ("view_commission_ledgers", "查看提成与PM保底台账"),
            ("manage_commission_ledgers", "维护提成导入与PM亏损台账"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["month"],
                condition=models.Q(status="ACTIVE"),
                name="payroll_comm_batch_active_m_uq",
            ),
            models.UniqueConstraint(
                fields=["month", "batch_version"],
                name="payroll_comm_batch_m_ver_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(month__day=1),
                name="payroll_comm_batch_m_day1",
            ),
            models.CheckConstraint(
                condition=models.Q(total_commission__gte=0),
                name="payroll_comm_batch_tot_nonneg",
            ),
        ]
        indexes = [
            models.Index(fields=["month", "-batch_version"], name="payroll_comm_batch_m_v_idx"),
        ]

    def __str__(self):
        return f"PayrollCommissionBatch:{self.month:%Y-%m}:v{self.batch_version}:{self.status}"


class PayrollCommissionImportRow(models.Model):
    """财务提成导入明细行；严格与 hr.Person 绑定并保留亏损核对提醒标记（绝不做二次扣减）。"""

    class PersonCategory(models.TextChoices):
        MANAGER = "MANAGER", "经理"
        ASSISTANT = "ASSISTANT", "助理"
        QA = "QA", "质检"

    id = models.BigAutoField(primary_key=True)
    batch = models.ForeignKey(PayrollCommissionBatch, on_delete=models.CASCADE, related_name="rows")
    person = models.ForeignKey(
        "hr.Person", on_delete=models.PROTECT, related_name="payroll_commission_rows"
    )
    employee_no_snapshot = models.CharField(max_length=64, blank=True, default="")
    person_name_snapshot = models.CharField(max_length=128, blank=True, default="")
    person_category = models.CharField(max_length=24, choices=PersonCategory.choices)
    finance_commission = models.DecimalField(
        max_digits=18, decimal_places=8, default=Decimal("0.00")
    )
    has_unsettled_loss_alert = models.BooleanField(default=False)
    unsettled_loss_snapshot = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    loss_alert_acknowledged = models.BooleanField(default=False)
    loss_alert_ack_note = models.CharField(max_length=500, blank=True, default="")
    loss_alert_ack_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    loss_alert_ack_at = models.DateTimeField(null=True, blank=True)
    remarks = models.CharField(max_length=500, blank=True, default="")
    source_row_no = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_commission_import_row"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["batch", "person", "person_category"],
                name="payroll_comm_row_b_p_cat_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(finance_commission__gte=0),
                name="payroll_comm_row_amt_nonneg",
            ),
            models.CheckConstraint(
                condition=models.Q(unsettled_loss_snapshot__gte=0),
                name="payroll_comm_row_loss_nonneg",
            ),
        ]
        indexes = [
            models.Index(fields=["batch", "person_category"], name="payroll_comm_row_b_cat_idx"),
        ]

    def __str__(self):
        return f"PayrollCommissionImportRow:{self.batch_id}:{self.person_id}:{self.person_category}"


class PayrollPmLossOpeningBatch(models.Model):
    """PM 历史未抵扣亏损期初余额导入批次追溯表。"""

    id = models.BigAutoField(primary_key=True)
    month = models.DateField()
    source_filename = models.CharField(max_length=255, blank=True, default="")
    source_sha256 = models.CharField(max_length=64, blank=True, default="")
    row_count = models.PositiveIntegerField(default=0)
    total_opening_balance = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    note = models.CharField(max_length=500, blank=True, default="")
    imported_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_pm_loss_opening_batch"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(month__day=1),
                name="payroll_pm_loss_ob_m_day1",
            ),
            models.CheckConstraint(
                condition=models.Q(total_opening_balance__gte=0),
                name="payroll_pm_loss_ob_tot_nonneg",
            ),
        ]
        indexes = [
            models.Index(fields=["month", "-created_at"], name="payroll_pm_loss_ob_m_ct_idx"),
        ]

    def __str__(self):
        return f"PayrollPmLossOpeningBatch:{self.month:%Y-%m}:{self.pk}"


class PayrollPmLossMonthlyEntry(models.Model):
    """PM 历史亏损月度结转与抵扣留痕台账（仅作留痕与对账提醒，绝不对财务导入净提成二次扣减）。"""

    class SourceType(models.TextChoices):
        OPENING_IMPORT = "OPENING_IMPORT", "期初批量导入"
        MANUAL = "MANUAL", "月度手工登记"

    id = models.BigAutoField(primary_key=True)
    person = models.ForeignKey(
        "hr.Person", on_delete=models.PROTECT, related_name="payroll_pm_loss_entries"
    )
    month = models.DateField()
    opening_balance = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    new_loss_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    offset_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    ending_balance = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    basis_note = models.CharField(max_length=500, blank=True, default="")
    source_type = models.CharField(
        max_length=24, choices=SourceType.choices, default=SourceType.MANUAL
    )
    opening_batch = models.ForeignKey(
        PayrollPmLossOpeningBatch,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="entries",
    )
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_pm_loss_monthly_entry"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["person", "month"],
                name="payroll_pm_loss_p_m_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(month__day=1),
                name="payroll_pm_loss_m_day1",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    opening_balance__gte=0,
                    new_loss_amount__gte=0,
                    offset_amount__gte=0,
                    ending_balance__gte=0,
                ),
                name="payroll_pm_loss_amts_nonneg",
            ),
        ]
        indexes = [
            models.Index(fields=["month", "ending_balance"], name="payroll_pm_loss_m_end_idx"),
            models.Index(fields=["person", "-month"], name="payroll_pm_loss_p_m_desc_idx"),
        ]

    def __str__(self):
        return f"PayrollPmLossMonthlyEntry:{self.person_id}:{self.month:%Y-%m}"


class PayrollCommissionFinalResult(models.Model):
    """月度 PM Offer 保底折算与就高比对最终提成结果（单向供二期算薪与职能经理样本池读取）。"""

    class HitSource(models.TextChoices):
        FINANCE_COMMISSION = "FINANCE_COMMISSION", "取财务提成"
        OFFER_GUARANTEE = "OFFER_GUARANTEE", "取Offer保底"
        GUARANTEE_NO_PROJECT = "GUARANTEE_NO_PROJECT", "未带项目直发保底"

    id = models.BigAutoField(primary_key=True)
    month = models.DateField()
    batch = models.ForeignKey(
        PayrollCommissionBatch,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="final_results",
    )
    person = models.ForeignKey(
        "hr.Person", on_delete=models.PROTECT, related_name="payroll_commission_final_results"
    )
    employee_no_snapshot = models.CharField(max_length=64, blank=True, default="")
    person_name_snapshot = models.CharField(max_length=128, blank=True, default="")
    person_category = models.CharField(
        max_length=24, choices=PayrollCommissionImportRow.PersonCategory.choices
    )
    finance_commission = models.DecimalField(
        max_digits=18, decimal_places=8, default=Decimal("0.00")
    )
    offer_monthly_guarantee = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    offer_guarantee_until = models.DateField(null=True, blank=True)
    month_working_days = models.PositiveSmallIntegerField(null=True, blank=True)
    guarantee_working_days = models.PositiveSmallIntegerField(null=True, blank=True)
    prorated_guarantee = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    hit_source = models.CharField(
        max_length=32, choices=HitSource.choices, default=HitSource.FINANCE_COMMISSION
    )
    final_commission = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    has_unsettled_loss_alert = models.BooleanField(default=False)
    unsettled_loss_balance = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    remarks = models.CharField(max_length=500, blank=True, default="")
    calculated_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    calculated_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_commission_final_result"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["month", "person", "person_category"],
                name="payroll_comm_fin_m_p_cat_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(month__day=1),
                name="payroll_comm_fin_m_day1",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    finance_commission__gte=0,
                    prorated_guarantee__gte=0,
                    final_commission__gte=0,
                    unsettled_loss_balance__gte=0,
                ),
                name="payroll_comm_fin_amts_nonneg",
            ),
        ]
        indexes = [
            models.Index(
                fields=["month", "person_category", "-finance_commission"],
                name="payroll_comm_fin_m_cat_amt_idx",
            ),
            models.Index(fields=["month", "hit_source"], name="payroll_comm_fin_m_hit_idx"),
        ]

    def __str__(self):
        return (
            f"PayrollCommissionFinalResult:{self.month:%Y-%m}:{self.person_id}:"
            f"{self.person_category}"
        )


# ---------------------------------------------------------------------------
# 薪资体系一期 · 闭环四：社保（五险）独立台账、两轮增减员与双模板对账
# 严格纯化为五险（养老、基本医疗、大额医疗互助、失业、工伤），严禁混入公积金。
# ---------------------------------------------------------------------------


class PayrollSocialSecurityProfile(models.Model):
    """员工五险参保档案（一人一主档，严格独立权限管控）。"""

    class Status(models.TextChoices):
        UNINSURED = "UNINSURED", "未参保"
        PENDING_ADD = "PENDING_ADD", "待增员"
        INSURED = "INSURED", "在保"
        DEFERRED = "DEFERRED", "暂缓参保（待补缴）"
        PENDING_REMOVE = "PENDING_REMOVE", "待减员"
        STOPPED = "STOPPED", "已停保"
        EXCEPTION = "EXCEPTION", "异常"

    person = models.OneToOneField(
        "hr.Person", on_delete=models.PROTECT, related_name="social_security_profile"
    )
    payroll_entity = models.ForeignKey(
        PayrollEntity, on_delete=models.PROTECT, related_name="social_security_profiles"
    )
    city = models.CharField(max_length=64, default="重庆")
    agency = models.CharField(max_length=128, blank=True, default="")
    start_month = models.DateField(null=True, blank=True)
    stop_month = models.DateField(null=True, blank=True)
    contribution_base = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.UNINSURED)
    manual_enrolled = models.BooleanField(default=False)
    defer_or_proxy_note = models.CharField(max_length=500, blank=True, default="")
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_social_security_profile"
        default_permissions = ()
        permissions = [
            ("view_social_security", "查看五险参保档案、两轮增减员与实缴对账台账"),
            ("manage_social_security", "维护五险档案、回执办理、导入实缴明细与对账处理"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(contribution_base__gte=0),
                name="payroll_ss_prof_base_nonneg",
            ),
            models.CheckConstraint(
                condition=models.Q(start_month__isnull=True) | models.Q(start_month__day=1),
                name="payroll_ss_prof_start_day1",
            ),
            models.CheckConstraint(
                condition=models.Q(stop_month__isnull=True) | models.Q(stop_month__day=1),
                name="payroll_ss_prof_stop_day1",
            ),
        ]
        indexes = [
            models.Index(fields=["payroll_entity", "status"], name="payroll_ss_prof_ent_st_idx"),
            models.Index(fields=["city", "status"], name="payroll_ss_prof_city_st_idx"),
        ]

    def __str__(self):
        return f"PayrollSocialSecurityProfile:{self.person_id}:{self.status}"


class PayrollSocialBaseHistory(models.Model):
    """员工五险缴费基数调基历史记录。"""

    profile = models.ForeignKey(
        PayrollSocialSecurityProfile,
        on_delete=models.CASCADE,
        related_name="base_histories",
    )
    effective_month = models.DateField()
    previous_base = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    new_base = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.CharField(max_length=500, blank=True, default="")
    changed_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_social_base_history"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(effective_month__day=1),
                name="payroll_ss_base_hist_m_day1",
            ),
            models.CheckConstraint(
                condition=models.Q(new_base__gte=0),
                name="payroll_ss_base_hist_new_nonneg",
            ),
        ]
        indexes = [
            models.Index(
                fields=["profile", "-effective_month", "-id"],
                name="payroll_ss_base_hist_p_m_idx",
            ),
        ]

    def __str__(self):
        return f"PayrollSocialBaseHistory:{self.profile_id}:{self.effective_month:%Y-%m}"


class PayrollSocialChangeTask(models.Model):
    """每月两轮五险增减员与转主体待办（回执驱动真实参保状态变更）。"""

    class TaskType(models.TextChoices):
        ADD = "ADD", "增员"
        REMOVE = "REMOVE", "减员"
        ENTITY_TRANSFER = "ENTITY_TRANSFER", "转主体变动"

    class BatchRound(models.TextChoices):
        FIRST_HALF = "FIRST_HALF", "上半月批次（当月15~20日）"
        SECOND_HALF_NEXT_MONTH = "SECOND_HALF_NEXT_MONTH", "下半月批次（次月月初）"
        MERGED_NEXT_FIRST_HALF = "MERGED_NEXT_FIRST_HALF", "已合并至次月上半月"
        MONTHLY_REMOVE = "MONTHLY_REMOVE", "当月减员批次"

    class Status(models.TextChoices):
        PENDING = "PENDING", "待办理"
        SUBMITTED = "SUBMITTED", "已提交"
        SUCCEEDED = "SUCCEEDED", "办理成功"
        FAILED = "FAILED", "办理失败"

    class TriggerSource(models.TextChoices):
        ONBOARDING = "ONBOARDING", "入职触发"
        CONVERSION = "CONVERSION", "转正/实习转全职触发"
        RESIGNATION = "RESIGNATION", "离职触发"
        ENTITY_CHANGE = "ENTITY_CHANGE", "主体变动触发"
        MANUAL = "MANUAL", "手工登记"

    person = models.ForeignKey(
        "hr.Person", on_delete=models.PROTECT, related_name="social_change_tasks"
    )
    profile = models.ForeignKey(
        PayrollSocialSecurityProfile,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="change_tasks",
    )
    payroll_entity = models.ForeignKey(
        PayrollEntity, on_delete=models.PROTECT, related_name="social_change_tasks"
    )
    month = models.DateField()
    task_type = models.CharField(max_length=24, choices=TaskType.choices)
    batch_round = models.CharField(max_length=32, choices=BatchRound.choices)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    trigger_source = models.CharField(
        max_length=24, choices=TriggerSource.choices, default=TriggerSource.MANUAL
    )
    trigger_date = models.DateField(null=True, blank=True)
    effective_month = models.DateField(null=True, blank=True)
    merged_into_month = models.DateField(null=True, blank=True)
    receipt_file = models.ForeignKey(
        "integration.FileObject",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="social_security_receipt_tasks",
    )
    receipt_uploaded_at = models.DateTimeField(null=True, blank=True)
    failure_reason = models.CharField(max_length=500, blank=True, default="")
    note = models.CharField(max_length=500, blank=True, default="")
    version = models.PositiveIntegerField(default=1)
    handled_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    handled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_social_change_task"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["person", "month", "task_type"],
                name="payroll_ss_task_p_m_t_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(month__day=1),
                name="payroll_ss_task_m_day1",
            ),
            models.CheckConstraint(
                condition=models.Q(effective_month__isnull=True) | models.Q(effective_month__day=1),
                name="payroll_ss_task_eff_day1",
            ),
            models.CheckConstraint(
                condition=models.Q(merged_into_month__isnull=True)
                | models.Q(merged_into_month__day=1),
                name="payroll_ss_task_merge_day1",
            ),
        ]
        indexes = [
            models.Index(
                fields=["month", "batch_round", "status"],
                name="payroll_ss_task_m_r_st_idx",
            ),
            models.Index(fields=["payroll_entity", "month"], name="payroll_ss_task_ent_m_idx"),
        ]

    def __str__(self):
        return f"PayrollSocialChangeTask:{self.month:%Y-%m}:{self.person_id}:{self.task_type}"


class PayrollSocialImportBatch(models.Model):
    """五险实缴双模板（重庆16+10列 .xls / 成都7列 .xlsx）批量导入批次。"""

    payroll_entity = models.ForeignKey(
        PayrollEntity, on_delete=models.PROTECT, related_name="social_import_batches"
    )
    default_month = models.DateField()
    file_count = models.PositiveIntegerField(default=0)
    total_detail_rows = models.PositiveIntegerField(default=0)
    imported_detail_rows = models.PositiveIntegerField(default=0)
    skipped_duplicate_rows = models.PositiveIntegerField(default=0)
    backpay_row_count = models.PositiveIntegerField(default=0)
    tax_receipt_count = models.PositiveIntegerField(default=0)
    personal_total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    company_total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    note = models.CharField(max_length=500, blank=True, default="")
    files_summary_json = models.JSONField(default=list, blank=True)
    imported_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_social_import_batch"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(default_month__day=1),
                name="payroll_ss_imp_batch_m_day1",
            ),
            models.CheckConstraint(
                condition=models.Q(personal_total__gte=0, company_total__gte=0),
                name="payroll_ss_imp_batch_amts_nonneg",
            ),
        ]
        indexes = [
            models.Index(
                fields=["payroll_entity", "default_month", "-created_at"],
                name="payroll_ss_imp_batch_em_idx",
            ),
        ]

    def __str__(self):
        return f"PayrollSocialImportBatch:{self.pk}:{self.default_month:%Y-%m}"


class PayrollSocialPaymentDetail(models.Model):
    """五险实缴明细行（支持重庆16列与成都7列，全文本身份证仅存脱敏与摘要）。"""

    class TemplateType(models.TextChoices):
        CQ_16 = "CQ_16", "重庆16列申报明细"
        CD_7 = "CD_7", "成都7列单险种明细"

    class InsuranceType(models.TextChoices):
        PENSION = "PENSION", "养老保险"
        MEDICAL = "MEDICAL", "基本医疗保险"
        LARGE_MEDICAL = "LARGE_MEDICAL", "大额医疗互助"
        UNEMPLOYMENT = "UNEMPLOYMENT", "失业保险"
        INJURY = "INJURY", "工伤保险"

    class PayerSide(models.TextChoices):
        PERSONAL = "PERSONAL", "个人缴纳"
        COMPANY = "COMPANY", "单位缴纳"

    batch = models.ForeignKey(
        PayrollSocialImportBatch, on_delete=models.PROTECT, related_name="details"
    )
    payroll_entity = models.ForeignKey(
        PayrollEntity, on_delete=models.PROTECT, related_name="social_payment_details"
    )
    person = models.ForeignKey(
        "hr.Person",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="social_payment_details",
    )
    fee_month = models.DateField()
    import_month = models.DateField()
    is_backpay = models.BooleanField(default=False)
    template_type = models.CharField(max_length=16, choices=TemplateType.choices)
    source_filename = models.CharField(max_length=255)
    source_row_no = models.PositiveIntegerField(default=1)
    person_name_raw = models.CharField(max_length=128)
    id_type = models.CharField(max_length=64, blank=True, default="")
    id_number_masked = models.CharField(max_length=64, blank=True, default="")
    id_number_digest = models.CharField(max_length=64, db_index=True)
    id_number_valid = models.BooleanField(default=True)
    agency = models.CharField(max_length=128, blank=True, default="")
    insurance_type = models.CharField(max_length=24, choices=InsuranceType.choices)
    payer_side = models.CharField(max_length=16, choices=PayerSide.choices)
    levy_item_raw = models.CharField(max_length=128, blank=True, default="")
    period_start = models.DateField()
    period_end = models.DateField()
    wage_base = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    contribution_base = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    rate = models.DecimalField(max_digits=8, decimal_places=6, default=Decimal("0.000000"))
    payable_amount = models.DecimalField(max_digits=18, decimal_places=8)
    dedup_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_social_payment_detail"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(fee_month__day=1, import_month__day=1),
                name="payroll_ss_pay_dtl_m_day1",
            ),
            models.CheckConstraint(
                condition=models.Q(payable_amount__gte=0),
                name="payroll_ss_pay_dtl_amt_nonneg",
            ),
        ]
        indexes = [
            models.Index(fields=["payroll_entity", "fee_month"], name="payroll_ss_pay_dtl_em_idx"),
            models.Index(fields=["person", "fee_month"], name="payroll_ss_pay_dtl_pm_idx"),
        ]

    def __str__(self):
        return f"PayrollSocialPaymentDetail:{self.fee_month:%Y-%m}:{self.insurance_type}"


class PayrollSocialTaxReceipt(models.Model):
    """重庆 10 列已缴费税票汇总表（仅核验主体总额，绝不重复计入按人扣款）。"""

    batch = models.ForeignKey(
        PayrollSocialImportBatch, on_delete=models.PROTECT, related_name="tax_receipts"
    )
    payroll_entity = models.ForeignKey(
        PayrollEntity, on_delete=models.PROTECT, related_name="social_tax_receipts"
    )
    fee_month = models.DateField()
    tax_receipt_no = models.CharField(max_length=128)
    levy_project = models.CharField(max_length=128, blank=True, default="")
    levy_item = models.CharField(max_length=128)
    paid_amount = models.DecimalField(max_digits=14, decimal_places=2)
    period_start = models.DateField()
    period_end = models.DateField()
    entry_date = models.DateField(null=True, blank=True)
    payment_date = models.DateField(null=True, blank=True)
    invoice_date = models.DateField(null=True, blank=True)
    agency = models.CharField(max_length=128, blank=True, default="")
    source_filename = models.CharField(max_length=255)
    dedup_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_social_tax_receipt"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(fee_month__day=1),
                name="payroll_ss_tax_rcpt_m_day1",
            ),
            models.CheckConstraint(
                condition=models.Q(paid_amount__gte=0),
                name="payroll_ss_tax_rcpt_amt_nonneg",
            ),
        ]
        indexes = [
            models.Index(fields=["payroll_entity", "fee_month"], name="payroll_ss_tax_rcpt_em_idx"),
        ]

    def __str__(self):
        return f"PayrollSocialTaxReceipt:{self.tax_receipt_no}:{self.paid_amount}"


class PayrollSocialMonthlySummary(models.Model):
    """按费款所属月沉淀的权威按人五险月度台账。"""

    class ReconciliationStatus(models.TextChoices):
        MATCHED = "MATCHED", "核对正常"
        ALERT = "ALERT", "存在预警"
        RESOLVED = "RESOLVED", "已核验处理"

    payroll_entity = models.ForeignKey(
        PayrollEntity, on_delete=models.PROTECT, related_name="social_monthly_summaries"
    )
    fee_month = models.DateField()
    person = models.ForeignKey(
        "hr.Person",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="social_monthly_summaries",
    )
    id_number_digest = models.CharField(max_length=64)
    id_number_masked = models.CharField(max_length=64, blank=True, default="")
    employee_no_snapshot = models.CharField(max_length=64, blank=True, default="")
    person_name_snapshot = models.CharField(max_length=128)
    personal_pension = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal("0.00"))
    personal_medical = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal("0.00"))
    personal_unemployment = models.DecimalField(
        max_digits=18, decimal_places=8, default=Decimal("0.00")
    )
    personal_total = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal("0.00"))
    company_total = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal("0.00"))
    has_backpay = models.BooleanField(default=False)
    is_company_borne_overdue = models.BooleanField(default=False)
    reconciliation_status = models.CharField(
        max_length=16,
        choices=ReconciliationStatus.choices,
        default=ReconciliationStatus.MATCHED,
    )
    detail_row_count = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_social_monthly_summary"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["payroll_entity", "fee_month", "id_number_digest"],
                name="payroll_ss_sum_e_m_id_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(fee_month__day=1),
                name="payroll_ss_sum_m_day1",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    personal_pension__gte=0,
                    personal_medical__gte=0,
                    personal_unemployment__gte=0,
                    personal_total__gte=0,
                    company_total__gte=0,
                ),
                name="payroll_ss_sum_amts_nonneg",
            ),
        ]
        indexes = [
            models.Index(fields=["payroll_entity", "fee_month"], name="payroll_ss_sum_em_idx"),
            models.Index(fields=["person", "fee_month"], name="payroll_ss_sum_pm_idx"),
        ]

    def __str__(self):
        return f"PayrollSocialMonthlySummary:{self.fee_month:%Y-%m}:{self.person_name_snapshot}"


class PayrollSocialReconciliationAlert(models.Model):
    """五险 5 类智能对账预警记录。"""

    class AlertKind(models.TextChoices):
        INSURED_MISSING_PAYMENT = "INSURED_MISSING_PAYMENT", "在保漏缴"
        STOPPED_OR_UNENROLLED_OVERPAID = "STOPPED_OR_UNENROLLED_OVERPAID", "停保/不在册多缴"
        NAME_MISMATCH = "NAME_MISMATCH", "姓名与主库不符"
        IDENTITY_OR_DUPLICATE = "IDENTITY_OR_DUPLICATE", "身份证异常或重复明细"
        AMOUNT_FLUCTUATION = "AMOUNT_FLUCTUATION", "金额较上月异常波动"

    payroll_entity = models.ForeignKey(
        PayrollEntity, on_delete=models.PROTECT, related_name="social_reconciliation_alerts"
    )
    fee_month = models.DateField()
    alert_kind = models.CharField(max_length=40, choices=AlertKind.choices)
    person = models.ForeignKey(
        "hr.Person",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="social_reconciliation_alerts",
    )
    employee_no_snapshot = models.CharField(max_length=64, blank=True, default="")
    person_name_snapshot = models.CharField(max_length=128, blank=True, default="")
    id_number_masked = models.CharField(max_length=64, blank=True, default="")
    alert_key = models.CharField(max_length=128)
    summary = models.CharField(max_length=500)
    detail_json = models.JSONField(default=dict, blank=True)
    is_resolved = models.BooleanField(default=False)
    resolve_note = models.CharField(max_length=500, blank=True, default="")
    resolved_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_social_reconciliation_alert"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["payroll_entity", "fee_month", "alert_kind", "alert_key"],
                name="payroll_ss_alert_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(fee_month__day=1),
                name="payroll_ss_alert_m_day1",
            ),
        ]
        indexes = [
            models.Index(
                fields=["payroll_entity", "fee_month", "is_resolved"],
                name="payroll_ss_alert_emr_idx",
            ),
        ]

    def __str__(self):
        return f"PayrollSocialReconciliationAlert:{self.fee_month:%Y-%m}:{self.alert_kind}"


class PayrollSocialOverdueCompanyExpense(models.Model):
    """公司承担离职逾期社保费用台账（绝不向离职员工追缴、绝不流向负实发算薪）。"""

    class SourceType(models.TextChoices):
        RECONCILIATION = "RECONCILIATION", "实缴对账自动识别"
        PAYROLL_NEGATIVE_GUARD = "PAYROLL_NEGATIVE_GUARD", "月度算薪负实发保护转入"

    payroll_entity = models.ForeignKey(
        PayrollEntity, on_delete=models.PROTECT, related_name="social_overdue_expenses"
    )
    fee_month = models.DateField()
    person = models.ForeignKey(
        "hr.Person", on_delete=models.PROTECT, related_name="social_overdue_expenses"
    )
    source_type = models.CharField(
        max_length=32, choices=SourceType.choices, default=SourceType.RECONCILIATION
    )
    employee_no_snapshot = models.CharField(max_length=64, blank=True, default="")
    person_name_snapshot = models.CharField(max_length=128)
    resignation_last_working_date = models.DateField(null=True, blank=True)
    personal_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    company_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    source_detail_ids = models.JSONField(default=list, blank=True)
    reason_note = models.CharField(max_length=500, blank=True, default="")
    updated_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_social_overdue_company_expense"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["payroll_entity", "fee_month", "person"],
                name="payroll_ss_overdue_emp_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(fee_month__day=1),
                name="payroll_ss_overdue_m_day1",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    personal_amount__gte=0, company_amount__gte=0, total_amount__gte=0
                ),
                name="payroll_ss_overdue_amts_nonneg",
            ),
        ]
        indexes = [
            models.Index(fields=["payroll_entity", "fee_month"], name="payroll_ss_overdue_em_idx"),
        ]

    def __str__(self):
        return f"PayrollSocialOverdueCompanyExpense:{self.fee_month:%Y-%m}:{self.person_id}"


class PayrollSocialSecurityNotice(models.Model):
    """五险停保强预警与对账异常站内通知（接入统一通知中心 payroll_social_security）。"""

    recipient = models.ForeignKey(
        "iam.User", on_delete=models.PROTECT, related_name="payroll_social_notices"
    )
    month = models.DateField()
    notice_kind = models.CharField(max_length=40, default="STOP_REMINDER")
    title = models.CharField(max_length=200)
    reason = models.CharField(max_length=500)
    severity = models.CharField(max_length=16, default="warning")
    target_url = models.CharField(max_length=255, default="/payroll/social-security")
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payroll_social_security_notice"
        default_permissions = ()
        indexes = [
            models.Index(
                fields=["recipient", "read_at", "-created_at"],
                name="payroll_ss_notice_rcp_idx",
            ),
        ]

    def __str__(self):
        return f"PayrollSocialSecurityNotice:{self.pk}:{self.recipient_id}"
