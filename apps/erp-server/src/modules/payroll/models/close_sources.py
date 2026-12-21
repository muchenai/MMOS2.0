"""月度只读采集的不可变资料清单；不替代一期人事或补贴台账。"""

from django.db import models


class PayrollNativeInputs(models.Model):
    draft = models.ForeignKey("payroll.MonthlyPayrollDraft", on_delete=models.PROTECT)
    generation = models.PositiveIntegerField()
    source_ref = models.CharField(max_length=128)
    snapshot = models.JSONField()
    digest = models.CharField(max_length=64)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=("draft", "generation"), name="salary_native_inputs_version"
            )
        ]

    def __str__(self):
        return f"PayrollNativeInputs:{self.pk}"


class PayrollCompanyBorneSocial(models.Model):
    row = models.OneToOneField("payroll.PayrollCloseRow", on_delete=models.PROTECT)
    fee_month = models.DateField()
    breakdown = models.JSONField()
    amount = models.DecimalField(max_digits=22, decimal_places=2)

    class Meta:
        default_permissions = ()

    def __str__(self):
        return f"PayrollCompanyBorneSocial:{self.pk}"


class PayrollClosingNotice(models.Model):
    class Kind(models.TextChoices):
        CORRECTION = "CORRECTION", "工资更正及工资条重新送达"
        TAX_MISSING = "TAX_MISSING", "当期个税未齐且无有效豁免"
        IDENTITY_UNVERIFIED = "IDENTITY_UNVERIFIED", "身份证件缺失或核验异常"
        BENEFIT_DIFFERENCE = "BENEFIT_DIFFERENCE", "五险或公积金对账有差额"
        MONTH_DIFFERENCE = "MONTH_DIFFERENCE", "整月工资勾稽不平"
        NEGATIVE_NET = "NEGATIVE_NET", "实发工资为负"

    action = models.ForeignKey("payroll.PayrollCloseAction", null=True, on_delete=models.PROTECT)
    draft = models.ForeignKey("payroll.MonthlyPayrollDraft", null=True, on_delete=models.PROTECT)
    revision = models.PositiveIntegerField(null=True)
    user = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    kind = models.CharField(max_length=24, choices=Kind.choices)
    read_at = models.DateTimeField(null=True)
    resolved_at = models.DateTimeField(null=True)
    state = models.CharField(max_length=12, default="PENDING")
    attempts = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=64, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=("action", "user", "kind"), name="salary_close_notice_once"
            ),
            models.UniqueConstraint(
                fields=("draft", "revision", "kind", "user"), name="salary_preflight_recipient_once"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        kind="CORRECTION",
                        action__isnull=False,
                        draft__isnull=True,
                        revision__isnull=True,
                    )
                    | (
                        models.Q(action__isnull=True, draft__isnull=False, revision__isnull=False)
                        & ~models.Q(kind="CORRECTION")
                    )
                ),
                name="salary_notice_source",
            ),
        ]
        indexes = [models.Index(fields=("state", "updated_at"), name="salary_notice_recovery")]

    def __str__(self):
        return f"PayrollClosingNotice:{self.pk}"


class PayrollRateApproval(models.Model):
    """月中变动且存在缺勤（O < L）或受控特殊行时的分段计薪核定记录。"""

    cycle = models.ForeignKey(
        "payroll.PayrollAttendanceCycle", on_delete=models.PROTECT, related_name="rate_approvals"
    )
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT, related_name="+")
    mode = models.CharField(max_length=24, default="REGULAR")
    source_ref = models.CharField(max_length=128)
    version = models.PositiveIntegerField(default=1)
    basis_digest = models.CharField(max_length=64)
    payload = models.JSONField(default=dict)
    reason = models.CharField(max_length=500)
    idempotency_key = models.UUIDField(null=True, blank=True)
    request_digest = models.CharField(max_length=64, default="")
    approved_by = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=("cycle", "person"), name="salary_rate_approval_cycle_person_uq"
            )
        ]

    def __str__(self):
        return f"PayrollRateApproval:{self.pk}"
