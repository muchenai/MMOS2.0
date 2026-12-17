"""标准补发表的不可变来源索引；金额、已核计算式仍以原调整历史为准。"""

from django.db import models


class PayrollArrearsImport(models.Model):
    draft = models.ForeignKey("payroll.MonthlyPayrollDraft", on_delete=models.PROTECT)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    key = models.UUIDField()
    source_sha256 = models.CharField(max_length=64)
    row_count = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        permissions = [("import_salary_arrears", "按标准补发表导入月薪补发")]
        constraints = [
            models.UniqueConstraint(fields=("actor", "key"), name="arrears_actor_key"),
            models.UniqueConstraint(fields=("draft", "source_sha256"), name="arrears_draft_file"),
            models.CheckConstraint(condition=models.Q(row_count__gt=0), name="arrears_nonempty"),
        ]

    def __str__(self):
        return f"PayrollArrearsImport:{self.pk}"


class PayrollArrearsImportLine(models.Model):
    batch = models.ForeignKey(PayrollArrearsImport, on_delete=models.PROTECT, related_name="lines")
    source_row = models.PositiveIntegerField()
    adjustment = models.OneToOneField("payroll.MonthlySalaryAdjustment", on_delete=models.PROTECT)
    # 仅存档，不执行、不作为核算公式、不进普通回执、试算投影或日志。
    ar_excel_formula = models.CharField(max_length=1024, blank=True)
    as_excel_formula = models.CharField(max_length=1024, blank=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=("batch", "source_row"), name="arrears_batch_row"),
        ]

    def __str__(self):
        return f"PayrollArrearsImportLine:{self.pk}"
