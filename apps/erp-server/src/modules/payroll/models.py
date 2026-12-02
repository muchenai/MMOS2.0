"""所属模块数据；历史 JSON 骨架仅保留存量结构，不代表业务实现完成。"""

import uuid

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

    def __str__(self):
        return f"PayrollBatch:{self.pk}"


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
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()

    def __str__(self):
        return f"CostGradeRateChange:{self.pk}"
