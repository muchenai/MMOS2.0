"""已确认报税工资段的实际补退税，不替代或重写旧的整月代扣事实。"""

from django.db import models


class PayrollTaxSegmentPosting(models.Model):
    batch = models.ForeignKey(
        "PayrollStatutoryBatch", on_delete=models.PROTECT, related_name="tax_segments"
    )
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT, related_name="+")
    entity = models.ForeignKey("PayrollEntity", on_delete=models.PROTECT, related_name="+")
    salary_month = models.DateField()
    fee_month = models.DateField()
    tax_type = models.CharField(max_length=16)
    monthly_wage = models.DecimalField(max_digits=24, decimal_places=2)
    segment_wage = models.DecimalField(max_digits=24, decimal_places=2)
    personal = models.DecimalField(max_digits=22, decimal_places=2)
    expected_entities = models.JSONField()
    # 0036 的原件保持 NULL；仅同一主体多税类的核准计划记录完整复合键。
    expected_parts = models.JSONField(null=True)
    basis_digest = models.CharField(max_length=64)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=("person", "salary_month", "entity"),
                condition=models.Q(expected_parts__isnull=True),
                name="tax_segment_whole_owner_salary",
            ),
            models.UniqueConstraint(
                fields=("person", "fee_month", "entity"),
                condition=models.Q(expected_parts__isnull=True),
                name="tax_segment_whole_owner_fee",
            ),
            models.UniqueConstraint(
                fields=("person", "salary_month", "entity", "tax_type"),
                name="tax_segment_salary_class",
            ),
            models.UniqueConstraint(
                fields=("person", "fee_month", "entity", "tax_type"), name="tax_segment_fee_class"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    salary_month__day=1,
                    fee_month__day=1,
                    tax_type__in=("工资薪金", "连续劳务", "非连续劳务"),
                ),
                name="tax_segment_months_and_type",
            ),
        ]

    def __str__(self):
        return f"PayrollTaxSegmentPosting:{self.pk}"


class PayrollWholeTaxRevision(models.Model):
    """同一整月占用的历次原件，按生效工资版本取最后一份，保留每版来源。"""

    posting = models.ForeignKey(
        "PayrollStatutoryPosting", on_delete=models.PROTECT, related_name="tax_revisions"
    )
    batch = models.ForeignKey(
        "PayrollStatutoryBatch", on_delete=models.PROTECT, related_name="whole_tax_revisions"
    )
    salary_version = models.PositiveIntegerField()
    previous_batch = models.ForeignKey(
        "PayrollStatutoryBatch", null=True, on_delete=models.PROTECT, related_name="+"
    )
    # 完整前序明细行 ID → 本修订实际使用的行 ID。相同表示复核后沿用。
    lineage = models.JSONField(null=True)
    reopen_action = models.ForeignKey(
        "PayrollCloseAction", null=True, on_delete=models.PROTECT, related_name="+"
    )
    tax_type = models.CharField(max_length=16)
    document_digest = models.CharField(max_length=64)
    basis_digest = models.CharField(max_length=64)
    personal = models.DecimalField(max_digits=22, decimal_places=2)
    reported_wage = models.DecimalField(max_digits=14, decimal_places=2, null=True)

    class Meta:
        default_permissions = ()
        permissions = [("correct_statutory_tax", "按反锁工资版本更正确认整月税单")]
        constraints = [
            models.UniqueConstraint(
                fields=("posting",),
                condition=models.Q(previous_batch__isnull=True),
                name="whole_tax_single_initial",
            ),
            models.UniqueConstraint(
                fields=("posting", "previous_batch"),
                condition=models.Q(previous_batch__isnull=False),
                name="whole_tax_single_successor",
            ),
            models.UniqueConstraint(fields=("posting", "batch"), name="whole_tax_post_batch"),
            models.CheckConstraint(
                condition=models.Q(
                    salary_version__gte=1, tax_type__in=("工资薪金", "连续劳务", "非连续劳务")
                ),
                name="whole_tax_valid_version_class",
            ),
        ]

    def __str__(self):
        return f"PayrollWholeTaxRevision:{self.pk}:v{self.salary_version}"
