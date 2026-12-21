"""二期独立收入申报，不能以正式工资归档或下载动作替代财务确认。"""

from django.db import models


class PayrollEntityScope(models.Model):
    """业务操作权之外的用户级主体限制；未配置时沿用已授予的全量范围。"""

    user = models.ForeignKey("iam.User", on_delete=models.CASCADE, related_name="+")
    purpose = models.CharField(max_length=4, choices=[("BANK", "发薪"), ("TAX", "报税")])
    entities = models.ManyToManyField("payroll.PayrollEntity", related_name="+", blank=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=("user", "purpose"), name="pay_entity_scope_unique")
        ]

    def __str__(self):
        return f"{self.__class__.__name__}:{self.pk}"


class TaxFilingVersion(models.Model):
    month = models.DateField()
    person_id = models.PositiveBigIntegerField()
    version = models.PositiveIntegerField()
    source_digest = models.CharField(max_length=64)
    taxable = models.DecimalField(max_digits=16, decimal_places=2)
    compensation_base = models.DecimalField(max_digits=16, decimal_places=2)
    compensation = models.DecimalField(max_digits=16, decimal_places=2, null=True)
    compensation_entity_id = models.PositiveBigIntegerField(null=True)
    compensation_tax_type = models.CharField(max_length=16, blank=True)
    compensation_project = models.CharField(max_length=40, blank=True)
    parts = models.JSONField()
    document_type = models.CharField(max_length=40)
    reason = models.CharField(max_length=500, blank=True)
    confirmed_by = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    confirmed_at = models.DateTimeField(auto_now_add=True)
    idempotency_key = models.UUIDField()
    request_digest = models.CharField(max_length=64)

    class Meta:
        default_permissions = ()
        permissions = [
            ("prepare_tax_filing", "按主体确认申报分项及生成报税底表"),
            ("confirm_tax_compensation", "财务确认及更正补偿金单报金额"),
            ("export_tax_filing", "按报税主体下载明文报税底表"),
            ("export_salary_bank", "按发薪主体导出四列发薪表"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=("month", "person_id", "version"), name="pay_filing_person_ver"
            ),
            models.UniqueConstraint(
                fields=("confirmed_by", "idempotency_key"), name="pay_filing_confirm_key"
            ),
        ]

    def __str__(self):
        return f"{self.__class__.__name__}:{self.pk}"


class TaxFilingExport(models.Model):
    month = models.DateField()
    entity = models.ForeignKey("payroll.PayrollEntity", on_delete=models.PROTECT, related_name="+")
    tax_type = models.CharField(max_length=16)
    digest = models.CharField(max_length=64)
    requested_by = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    idempotency_key = models.UUIDField()
    state = models.CharField(max_length=12, default="QUEUED")
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.CharField(max_length=200, blank=True)
    storage_key = models.CharField(max_length=300, blank=True)
    key_version = models.CharField(max_length=64, blank=True)
    sha256 = models.CharField(max_length=64, blank=True)
    people = models.PositiveIntegerField(default=0)
    total = models.DecimalField(max_digits=22, decimal_places=2, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    downloaded_at = models.DateTimeField(null=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=("requested_by", "idempotency_key"), name="pay_filing_export_key"
            )
        ]
        indexes = [
            models.Index(
                fields=["month", "entity", "tax_type", "digest"], name="pay_filing_export_scope"
            )
        ]

    def __str__(self):
        return f"{self.__class__.__name__}:{self.pk}"
