"""一次性审批和五险原始明细首次归属的锁账行。后续更正版本保留各自的明细快照。"""

from django.db import models


class PayrollSourceClaim(models.Model):
    group = models.CharField(max_length=12)
    detail_key = models.CharField(max_length=160)
    source_month = models.DateField()
    recurring = models.BooleanField(default=False)
    first_row = models.ForeignKey("payroll.PayrollCloseRow", on_delete=models.PROTECT)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=("group", "detail_key"), name="salary_source_detail_once"
            ),
            models.CheckConstraint(
                condition=models.Q(group__in=("benefits", "insurance"), source_month__day=1),
                name="salary_source_claim_valid",
            ),
        ]

    def __str__(self):
        return f"PayrollSourceClaim:{self.pk}"
