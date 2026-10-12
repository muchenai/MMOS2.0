"""所属模块数据；历史 JSON 骨架仅保留存量结构，不代表业务实现完成。"""

from django.db import models


class PersonLifecycleHistory(models.Model):
    id = models.BigAutoField(primary_key=True)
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
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "employment_contract"

    def __str__(self):
        return f"EmploymentContract:{self.pk}"


class PersonnelChange(models.Model):
    id = models.BigAutoField(primary_key=True)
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
        constraints = [
            models.UniqueConstraint(
                fields=["person", "idempotency_key"], name="hr_person_change_request_unique"
            )
        ]

    def __str__(self):
        return f"PersonnelChange:{self.pk}"


class ProbationConversion(models.Model):
    id = models.BigAutoField(primary_key=True)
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
