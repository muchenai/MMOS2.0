"""二期独立保障档案。HR、一期五险和薪资档案均不是本模块的写入对象。"""

from django.db import models
from django.db.models import Q


class CoverageRecord(models.Model):
    class Meta:
        abstract = True

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class CoverageProfile(CoverageRecord):
    kind = models.CharField(max_length=12, choices=(("FUND", "公积金"), ("LIABILITY", "责任险")))
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    entity = models.ForeignKey("payroll.PayrollEntity", on_delete=models.PROTECT)
    # 待办状态由任务投影；这里的实际状态只准由成功回执变更。
    state = models.CharField(max_length=12, default="NONE")
    start_month = models.DateField(null=True)
    stop_month = models.DateField(null=True)
    effective_on = models.DateField(null=True)
    city = models.CharField(max_length=80, blank=True)
    account_tail = models.CharField(max_length=4, blank=True)
    private_detail = models.TextField(blank=True)
    key_version = models.CharField(max_length=64, blank=True)
    base = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    personal_rate = models.DecimalField(max_digits=7, decimal_places=4, null=True)
    employer_rate = models.DecimalField(max_digits=7, decimal_places=4, null=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        permissions = [
            ("view_housing_fund", "查看公积金档案及实缴对账"),
            ("manage_housing_fund", "办理公积金增减员及回执"),
            ("view_intern_liability", "查看线下实习生责任险台账"),
            ("manage_intern_liability", "办理责任险增减员与账单"),
            ("confirm_liability_bills", "确认责任险月度缴费退费账单"),
        ]
        constraints = [
            models.UniqueConstraint(fields=("kind", "person", "entity"), name="cov_profile_uq"),
            models.UniqueConstraint(
                fields=("kind", "person"), condition=Q(state="ACTIVE"), name="cov_one_active"
            ),
        ]


class CoverageTask(CoverageRecord):
    profile = models.ForeignKey(CoverageProfile, on_delete=models.PROTECT, related_name="tasks")
    action = models.CharField(max_length=12)
    event_on = models.DateField()
    batch_month = models.DateField()
    round = models.CharField(max_length=12)
    source = models.CharField(max_length=64)
    source_key = models.CharField(max_length=64, unique=True)
    rule_digest = models.CharField(max_length=64)
    status = models.CharField(max_length=12, default="PENDING")
    version = models.PositiveIntegerField(default=1)
    fee_month = models.DateField(null=True)
    effective_on = models.DateField(null=True)
    handled_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=("profile",),
                condition=Q(status__in=("PENDING", "SUBMITTED", "FAILED")),
                name="cov_one_open_task",
            )
        ]
        indexes = [
            models.Index(fields=("batch_month", "round", "status"), name="cov_task_month_idx")
        ]


class CoverageEvidence(CoverageRecord):
    task = models.ForeignKey(CoverageTask, on_delete=models.PROTECT, related_name="receipts")
    task_version = models.PositiveIntegerField()
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    fingerprint = models.CharField(max_length=64)
    # 上传后先持久化密文；提交后归档到私有 Storage，归档成功才可办理。
    encrypted_stage = models.BinaryField(null=True)
    key_version = models.CharField(max_length=64)
    storage_path = models.CharField(max_length=300, blank=True)
    archive_state = models.CharField(max_length=12, default="PENDING")
    outcome = models.CharField(max_length=12, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=("task", "task_version", "fingerprint"), name="cov_receipt_once"
            )
        ]


class CoverageBill(CoverageRecord):
    entity = models.ForeignKey("payroll.PayrollEntity", on_delete=models.PROTECT)
    month = models.DateField()
    status = models.CharField(max_length=12, default="REVIEW")
    version = models.PositiveIntegerField(default=1)
    source_kind = models.CharField(max_length=12)
    source_digest = models.CharField(max_length=64)
    rule_digest = models.CharField(max_length=64)
    roster_digest = models.CharField(max_length=64)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    confirmed_by = models.ForeignKey(
        "iam.User", on_delete=models.PROTECT, null=True, related_name="+"
    )
    confirmed_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=("entity", "month"),
                condition=Q(status="CONFIRMED"),
                name="cov_month_confirmed_once",
            )
        ]


class CoverageBillLine(CoverageRecord):
    bill = models.ForeignKey(CoverageBill, on_delete=models.PROTECT, related_name="lines")
    profile = models.ForeignKey(CoverageProfile, on_delete=models.PROTECT)
    premium = models.DecimalField(max_digits=14, decimal_places=2)
    refund = models.DecimalField(max_digits=14, decimal_places=2)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=("bill", "profile"), name="cov_bill_person_once"),
            models.CheckConstraint(
                condition=Q(premium__gte=0, refund__gte=0), name="cov_bill_nonnegative"
            ),
        ]


class CoverageNotice(CoverageRecord):
    kind = models.CharField(max_length=12)
    day = models.DateField()
    code = models.CharField(max_length=48)
    recipient = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    count = models.PositiveIntegerField()
    status = models.CharField(max_length=16, default="PENDING")
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.CharField(max_length=48, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=("kind", "day", "code", "recipient"), name="cov_notice_once"
            )
        ]


class CoverageOperation(CoverageRecord):
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    key_digest = models.CharField(max_length=64)
    payload_digest = models.CharField(max_length=64)
    kind = models.CharField(max_length=12)
    action = models.CharField(max_length=32)
    result = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=("actor", "key_digest"), name="cov_actor_key_once")
        ]


class CoverageFundSource(CoverageRecord):
    file = models.OneToOneField(
        "payroll.PayrollStatutoryFile", on_delete=models.PROTECT, related_name="fund_source"
    )
    contribution_type = models.CharField(max_length=8)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(contribution_type__in=("NORMAL", "BACKPAY")),
                name="cov_fund_source_type",
            )
        ]


class CoverageFundContribution(CoverageRecord):
    row = models.OneToOneField(
        "payroll.PayrollStatutoryRow", on_delete=models.PROTECT, related_name="fund_contribution"
    )
    receipt = models.ForeignKey(CoverageEvidence, on_delete=models.PROTECT, null=True)
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    entity = models.ForeignKey("payroll.PayrollEntity", on_delete=models.PROTECT)
    fee_month = models.DateField()
    salary_month = models.DateField()
    contribution_type = models.CharField(max_length=8)
    document_digest = models.CharField(max_length=64)
    personal = models.DecimalField(max_digits=14, decimal_places=2)
    employer = models.DecimalField(max_digits=14, decimal_places=2)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=("entity", "person", "fee_month", "contribution_type"),
                name="cov_contrib_person_fee",
            ),
            models.UniqueConstraint(
                fields=("entity", "person", "salary_month", "contribution_type"),
                name="cov_contrib_person_salary",
            ),
            models.UniqueConstraint(
                fields=("entity", "fee_month", "document_digest", "contribution_type"),
                name="cov_contrib_document_fee",
            ),
            models.CheckConstraint(
                condition=Q(personal__gte=0, employer__gte=0)
                & (
                    Q(contribution_type="NORMAL")
                    | Q(contribution_type="BACKPAY", receipt__isnull=False)
                ),
                name="cov_contrib_receipt_type",
            ),
        ]


class CoverageRuleConfig(CoverageRecord):
    """公积金与雇主责任险月度办理规则数据库配置（自动顺延至后续月份）。

    以这里发布的规则为准；环境变量 PAYROLL_BENEFIT_COVERAGE_CONFIG
    只在本月没有已发布规则时作初始化。
    """

    kind = models.CharField(max_length=12, choices=(("FUND", "公积金"), ("LIABILITY", "责任险")))
    effective_from_month = models.DateField()
    version_label = models.CharField(max_length=64)
    source_ref = models.CharField(max_length=128)
    config_json = models.JSONField(default=dict)
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=("kind", "effective_from_month"), name="cov_rule_cfg_kind_month_uq"
            )
        ]


class CoverageIncidentRecord(CoverageRecord):
    """雇主责任险人员记录下的出险补充备注与加密附件留痕（不改写人事主库资料）。"""

    profile = models.ForeignKey(CoverageProfile, on_delete=models.PROTECT, related_name="incidents")
    note = models.CharField(max_length=500)
    attachment_name = models.CharField(max_length=200, blank=True)
    fingerprint = models.CharField(max_length=64, blank=True)
    encrypted_stage = models.BinaryField(null=True)
    key_version = models.CharField(max_length=64, blank=True)
    storage_path = models.CharField(max_length=300, blank=True)
    archive_state = models.CharField(max_length=12, default="NONE")
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
