"""正式薪资快照、归档、成本与锁账联动证据。金额不进入普通日志。"""

from django.db import models


class PayrollCalculation(models.Model):
    draft = models.ForeignKey(
        "payroll.MonthlyPayrollDraft", on_delete=models.PROTECT, related_name="calculations"
    )
    version = models.PositiveIntegerField()
    revision = models.PositiveIntegerField()
    digest = models.CharField(max_length=64)
    snapshot = models.JSONField()
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        permissions = [
            ("prepare_monthly_salary", "固化月薪试算并送审"),
            ("lock_monthly_salary", "飞书终审后锁定工资月"),
            ("reopen_monthly_salary", "有依据地反锁并更正工资月"),
            ("waive_monthly_income_tax", "确认本月个税豁免"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=("draft", "version", "revision", "digest"),
                name="salary_calculation_unique_proof",
            )
        ]

    def __str__(self):
        return f"PayrollCalculation:{self.pk}"


class PayrollCloseVersion(models.Model):
    draft = models.ForeignKey(
        "payroll.MonthlyPayrollDraft", on_delete=models.PROTECT, related_name="closed_versions"
    )
    calculation = models.OneToOneField(PayrollCalculation, on_delete=models.PROTECT)
    month = models.DateField()
    version = models.PositiveIntegerField()
    digest = models.CharField(max_length=64)
    approval_ref = models.CharField(max_length=128, unique=True)
    approval_evidence = models.JSONField()
    reason = models.CharField(max_length=500, blank=True)
    totals = models.JSONField()
    locked_by = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    locked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=("month", "version"), name="salary_close_month_version")
        ]

    def __str__(self):
        return f"PayrollCloseVersion:{self.pk}:v{self.version}"


class PayrollCloseRow(models.Model):
    close = models.ForeignKey(
        PayrollCloseVersion, on_delete=models.PROTECT, related_name="salary_rows"
    )
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT, related_name="+")
    snapshot = models.JSONField()
    identity_ciphertext = models.TextField()
    key_version = models.CharField(max_length=64)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=("close", "person"), name="salary_close_person_row")
        ]

    def __str__(self):
        return f"PayrollCloseRow:{self.pk}"


class PayrollApprovedCost(models.Model):
    row = models.ForeignKey(PayrollCloseRow, on_delete=models.PROTECT, related_name="cost_facts")
    project = models.ForeignKey(
        "annotation.Project", null=True, on_delete=models.PROTECT, related_name="+"
    )
    day = models.DateField()
    hours = models.DecimalField(max_digits=24, decimal_places=6)
    taxable = models.DecimalField(max_digits=22, decimal_places=2)
    net = models.DecimalField(max_digits=22, decimal_places=2)
    employer_social = models.DecimalField(max_digits=22, decimal_places=2)
    employer_fund = models.DecimalField(max_digits=22, decimal_places=2)
    company_borne = models.DecimalField(max_digits=22, decimal_places=2)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=("row", "project", "day"),
                nulls_distinct=False,
                name="salary_cost_row_project_date",
            )
        ]
        indexes = [models.Index(fields=("project", "day"), name="salary_cost_scope_idx")]

    def __str__(self):
        return f"PayrollApprovedCost:{self.pk}"


class PayrollTrainingReservation(models.Model):
    payable = models.OneToOneField("payroll.TrainingSubsidyPayable", on_delete=models.PROTECT)
    row = models.ForeignKey(PayrollCloseRow, on_delete=models.PROTECT, related_name="+")

    class Meta:
        default_permissions = ()

    def __str__(self):
        return f"PayrollTrainingReservation:{self.pk}"


class PayrollTaxWaiver(models.Model):
    filing_version = models.ForeignKey(
        "payroll.TaxFilingVersion", null=True, on_delete=models.PROTECT, related_name="+"
    )
    draft = models.ForeignKey("payroll.MonthlyPayrollDraft", on_delete=models.PROTECT)
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    taxable = models.DecimalField(max_digits=22, decimal_places=2)
    active = models.BooleanField()
    reason = models.CharField(max_length=500)
    authority_ref = models.CharField(max_length=128)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        indexes = [models.Index(fields=("draft", "person", "-id"), name="salary_waiver_lookup")]

    def __str__(self):
        return f"PayrollTaxWaiver:{self.pk}"


class PayrollCloseAction(models.Model):
    draft = models.ForeignKey("payroll.MonthlyPayrollDraft", on_delete=models.PROTECT)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    key = models.UUIDField()
    action = models.CharField(max_length=24)
    payload_digest = models.CharField(max_length=64)
    reference = models.PositiveBigIntegerField()
    reason = models.CharField(max_length=500, blank=True)
    evidence_ref = models.CharField(max_length=128, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=("actor", "key"), name="salary_close_request_key")
        ]

    def __str__(self):
        return f"PayrollCloseAction:{self.pk}"
