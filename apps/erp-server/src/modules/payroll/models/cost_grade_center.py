"""MMOS 2.0 人员成本等级动态变更与配置中心模型（F01/F02/F03）。

设计约束：
- 与 `MonthlyCostLabelRate` 严格解耦：单价沿用与影响区间截止仅归属 `MonthlyCostLabelRate`，
  修改名称/薪资区间/中位值/级档定位/人员画像不会截断或污染单价沿用链。
- 交付范围与岗位映射均按生效月版本化，精确引用 Organization / Position ID。
"""

from __future__ import annotations

from django.db import models


class CostGradeStandard(models.Model):
    """按生效月版本化的 16 项成本等级标准（名称、区间、中位值、定位、人员画像）。"""

    class MedianUnit(models.TextChoices):
        MONTHLY = "MONTHLY", "元/月"
        DAILY = "DAILY", "元/天"

    id = models.BigAutoField(primary_key=True)
    month = models.DateField()
    label = models.CharField(max_length=32)
    display_name = models.CharField(max_length=32)
    salary_lower = models.PositiveIntegerField(null=True, blank=True)
    salary_upper = models.PositiveIntegerField(null=True, blank=True)
    median_value = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    median_unit = models.CharField(
        max_length=16, choices=MedianUnit.choices, default=MedianUnit.MONTHLY
    )
    positioning = models.CharField(max_length=128, blank=True, default="")
    persona = models.TextField(blank=True, default="")
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_cost_grade_standard"
        default_permissions = ()
        permissions = [
            ("view_cost_grade_standards", "查看成本等级标准、区间与画像"),
            ("manage_cost_grade_standards", "维护成本等级标准、区间、画像与岗位映射"),
            ("view_cost_grade_mappings", "查看交付范围与岗位成本映射"),
            ("publish_cost_grade_reevaluation", "发布成本等级改版并触发全员批量重评"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["month", "label"], name="payroll_cg_std_month_label_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(month__day=1), name="payroll_cg_std_month_first"
            ),
            models.CheckConstraint(
                condition=models.Q(median_value__isnull=True) | models.Q(median_value__gt=0),
                name="payroll_cg_std_median_pos",
            ),
        ]
        indexes = [
            models.Index(fields=["label", "-month"], name="payroll_cg_std_label_m_idx"),
        ]

    def __str__(self):
        return f"CostGradeStandard:{self.month:%Y-%m}:{self.label}"


class CostGradeDeliveryScopeVersion(models.Model):
    """按生效月版本化的纳入成本分级交付部门范围头表。"""

    id = models.BigAutoField(primary_key=True)
    month = models.DateField(unique=True)
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_cost_grade_delivery_scope_version"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(month__day=1), name="payroll_cg_scope_month_first"
            ),
        ]

    def __str__(self):
        return f"CostGradeDeliveryScopeVersion:{self.month:%Y-%m}:v{self.version}"


class CostGradeDeliveryScopeItem(models.Model):
    """交付部门范围明细：精确引用 organization.Organization ID，支持后代子树展开。"""

    id = models.BigAutoField(primary_key=True)
    scope_version = models.ForeignKey(
        CostGradeDeliveryScopeVersion, on_delete=models.CASCADE, related_name="items"
    )
    organization = models.ForeignKey(
        "organization.Organization",
        on_delete=models.PROTECT,
        related_name="cost_grade_delivery_scope_items",
    )
    include_descendants = models.BooleanField(default=True)

    class Meta:
        db_table = "payroll_cost_grade_delivery_scope_item"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["scope_version", "organization"], name="payroll_cg_scope_item_uq"
            ),
        ]

    def __str__(self):
        return f"CostGradeDeliveryScopeItem:{self.scope_version_id}:{self.organization_id}"


class CostGradePositionMapping(models.Model):
    """按生效月版本化的精确岗位成本路径映射表（彻底替代字符串模糊匹配）。"""

    class PathType(models.TextChoices):
        FIXED_MANAGEMENT = "FIXED_MANAGEMENT", "项目管理固定档"
        DELIVERY_INTERN = "DELIVERY_INTERN", "交付实习生档"
        PROFESSIONAL_BAND = "PROFESSIONAL_BAND", "专业序列薪资区间"

    class LocationMode(models.TextChoices):
        ANY = "ANY", "不限"
        ONLINE = "ONLINE", "线上"
        OFFLINE = "OFFLINE", "线下"

    id = models.BigAutoField(primary_key=True)
    month = models.DateField()
    position = models.ForeignKey(
        "organization.Position",
        on_delete=models.PROTECT,
        related_name="cost_grade_mappings",
    )
    path_type = models.CharField(max_length=32, choices=PathType.choices)
    target_label = models.CharField(max_length=32, blank=True, default="")
    location_mode = models.CharField(
        max_length=16, choices=LocationMode.choices, default=LocationMode.ANY
    )
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_cost_grade_position_mapping"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["month", "position"],
                condition=models.Q(is_active=True),
                name="payroll_cg_pos_map_month_pos_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(month__day=1), name="payroll_cg_pos_map_month_first"
            ),
        ]
        indexes = [
            models.Index(fields=["position", "-month"], name="payroll_cg_pos_map_pos_m_idx"),
            models.Index(fields=["month", "is_active"], name="payroll_cg_pos_map_m_act_idx"),
        ]

    def __str__(self):
        return (
            f"CostGradePositionMapping:{self.month:%Y-%m}:"
            f"pos={self.position_id}->{self.path_type}:{self.target_label}"
        )


class CostGradeReevaluationBatch(models.Model):
    """F03 规则/映射改版试算预览与批量重评批次表（含 2027-01 上线存量校准）。"""

    class Mode(models.TextChoices):
        RULE_CHANGE = "RULE_CHANGE", "规则/映射改版重评"
        CUTOVER_CALIBRATION = "CUTOVER_CALIBRATION", "上线存量全量校准"

    class Status(models.TextChoices):
        PREVIEW = "PREVIEW", "试算预览"
        RUNNING = "RUNNING", "执行中"
        COMPLETED = "COMPLETED", "已完成"
        PARTIAL_FAILED = "PARTIAL_FAILED", "部分失败待重试"

    id = models.BigAutoField(primary_key=True)
    target_month = models.DateField()
    mode = models.CharField(max_length=32, choices=Mode.choices, default=Mode.RULE_CHANGE)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.PREVIEW)
    preview_digest = models.CharField(max_length=64, db_index=True)
    draft_payload = models.JSONField(default=dict, blank=True)
    overwrite_manual = models.BooleanField(default=False)
    reason = models.CharField(max_length=200, blank=True, default="")
    total_evaluated = models.PositiveIntegerField(default=0)
    upgraded_count = models.PositiveIntegerField(default=0)
    downgraded_count = models.PositiveIntegerField(default=0)
    added_count = models.PositiveIntegerField(default=0)
    cancelled_count = models.PositiveIntegerField(default=0)
    special_preserved_count = models.PositiveIntegerField(default=0)
    unchanged_count = models.PositiveIntegerField(default=0)
    pending_salary_count = models.PositiveIntegerField(default=0)
    recalculation_ids = models.JSONField(default=list, blank=True)
    previewed_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    published_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    previewed_at = models.DateTimeField(auto_now_add=True)
    published_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_cost_grade_reeval_batch"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(target_month__day=1), name="payroll_cg_reeval_month_first"
            ),
        ]
        indexes = [
            models.Index(
                fields=["target_month", "status", "-previewed_at"],
                name="payroll_cg_reeval_m_st_idx",
            ),
        ]

    def __str__(self):
        return f"CostGradeReevaluationBatch:{self.pk}:{self.target_month:%Y-%m}:{self.status}"


class CostGradeReevaluationItem(models.Model):
    """F03 试算与批量重评逐人明细。"""

    class ChangeCategory(models.TextChoices):
        UPGRADED = "UPGRADED", "升档"
        DOWNGRADED = "DOWNGRADED", "降档"
        ADDED = "ADDED", "新增标签"
        CANCELLED = "CANCELLED", "取消标签"
        SPECIAL_PRESERVED = "SPECIAL_PRESERVED", "特殊方案保留"
        UNCHANGED = "UNCHANGED", "不变"
        PENDING_SALARY = "PENDING_SALARY", "缺薪资待补"
        MANUAL_PRESERVED = "MANUAL_PRESERVED", "保留本月人工纠错"
        MANUAL_OVERWRITTEN = "MANUAL_OVERWRITTEN", "覆盖本月人工纠错"

    id = models.BigAutoField(primary_key=True)
    batch = models.ForeignKey(
        CostGradeReevaluationBatch, on_delete=models.CASCADE, related_name="items"
    )
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT, related_name="+")
    employee_no = models.CharField(max_length=64, blank=True, default="")
    person_name = models.CharField(max_length=128)
    department_name = models.CharField(max_length=128, blank=True, default="")
    position_name = models.CharField(max_length=128, blank=True, default="")
    salary_basis = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    before_label = models.CharField(max_length=64, blank=True, default="")
    before_status = models.CharField(max_length=32, blank=True, default="")
    after_label = models.CharField(max_length=64, blank=True, default="")
    after_status = models.CharField(max_length=32, blank=True, default="")
    change_category = models.CharField(max_length=32, choices=ChangeCategory.choices)
    specialist_m_nonzero = models.BooleanField(default=False)
    has_manual_override = models.BooleanField(default=False)
    special_plan_preserved = models.BooleanField(default=False)
    location_conflict = models.BooleanField(default=False)
    note = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        db_table = "payroll_cost_grade_reeval_item"
        default_permissions = ()
        indexes = [
            models.Index(
                fields=["batch", "change_category", "id"], name="payroll_cg_reeval_itm_cat_idx"
            ),
            models.Index(fields=["batch", "person"], name="payroll_cg_reeval_itm_per_idx"),
        ]

    def __str__(self):
        return f"CostGradeReevaluationItem:{self.batch_id}:{self.person_id}:{self.change_category}"
