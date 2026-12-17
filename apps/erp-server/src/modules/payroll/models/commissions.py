"""利润提成：试算留版，确认后追加财务事实，不更新经营或工资底座。"""

from django.db import models


class _CommissionRecord(models.Model):
    class Meta:
        abstract = True

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ProfitCommissionBatch(_CommissionRecord):
    month = models.DateField(unique=True)
    version = models.PositiveIntegerField(default=0)
    confirmed_at = models.DateTimeField(null=True)
    confirmed_by = models.ForeignKey("iam.User", null=True, on_delete=models.PROTECT)
    confirm_key = models.UUIDField(null=True)

    class Meta:
        default_permissions = ()
        permissions = [
            ("view_profit_commissions", "查看项目利润提成"),
            ("manage_profit_commissions", "试算与核对项目利润提成"),
            ("confirm_profit_commissions", "确认项目利润提成与亏损结转"),
            ("export_profit_commissions", "导出已确认项目利润提成"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(month__day=1), name="commission_month_first"),
            models.UniqueConstraint(
                fields=["confirmed_by", "confirm_key"], name="commission_confirm_key"
            ),
        ]


class ProfitCommissionRevision(_CommissionRecord):
    batch = models.ForeignKey(
        ProfitCommissionBatch, on_delete=models.PROTECT, related_name="revisions"
    )
    version = models.PositiveIntegerField()
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    request_key = models.UUIDField()
    request_digest = models.CharField(max_length=64)
    inputs = models.JSONField()
    snapshot = models.JSONField()
    fingerprint = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["batch", "version"], name="commission_revision_uq"),
            models.UniqueConstraint(fields=["actor", "request_key"], name="commission_trial_key"),
        ]


class ProfitCommissionCompletion(_CommissionRecord):
    """只确认该版 AH/AI 补充，不更新原过账批、发票认领、角色分配或亏损流水。"""

    revision = models.OneToOneField(
        ProfitCommissionRevision, on_delete=models.PROTECT, related_name="completion"
    )
    confirmed_by = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    confirm_key = models.UUIDField()
    confirmed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["confirmed_by", "confirm_key"], name="commission_completion_key_uq"
            )
        ]


class ProfitCommissionClaim(_CommissionRecord):
    """整票＋角色只认领一次；合并发票可含多子项目、多次分配。无票试标使用独立命名空间。"""

    revision = models.ForeignKey(ProfitCommissionRevision, on_delete=models.PROTECT)
    source = models.CharField(max_length=80)
    role = models.CharField(max_length=16)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["source", "role"], name="commission_source_role_uq")
        ]


class ProfitCommissionAllocation(_CommissionRecord):
    claim = models.ForeignKey(
        ProfitCommissionClaim, on_delete=models.PROTECT, related_name="allocations"
    )
    line = models.CharField(max_length=80)
    project_id = models.PositiveBigIntegerField(null=True)
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    # 分配使用十进制全文，不能在开票行把提成提早截为分。
    amount = models.TextField()
    basis = models.JSONField()

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["claim", "line", "person"], name="commission_allocation_uq"
            )
        ]


class ProfitCommissionLossEntry(_CommissionRecord):
    revision = models.ForeignKey(ProfitCommissionRevision, on_delete=models.PROTECT)
    month = models.DateField()
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    opening = models.TextField()
    profit = models.TextField()
    closing = models.TextField()
    basis = models.CharField(max_length=240)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["person", "month"], name="commission_loss_person_month")
        ]


class ProfitCommissionResult(_CommissionRecord):
    revision = models.ForeignKey(ProfitCommissionRevision, on_delete=models.PROTECT)
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    employee_no = models.CharField(max_length=64)
    name = models.CharField(max_length=200)
    components = models.JSONField()
    salary_columns = models.JSONField()
    manager_sample = models.TextField(null=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["revision", "person"], name="commission_result_person_uq"
            )
        ]
