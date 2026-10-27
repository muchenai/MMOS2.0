"""所属模块数据；历史 JSON 骨架仅保留存量结构，不代表业务实现完成。"""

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
    """Exact-name monthly schedule, independent of legacy JSON cost rows."""

    position_name = models.CharField(max_length=128)
    effective_month = models.DateField()
    daily_cost = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    source_reference = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payroll_position_cost_version"
        constraints = [
            models.UniqueConstraint(
                fields=["position_name", "effective_month"], name="payroll_cost_name_month_uq"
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
