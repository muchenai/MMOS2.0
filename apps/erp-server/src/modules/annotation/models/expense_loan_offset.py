from django.conf import settings
from django.db import models


class ExpenseLoanOffset(models.Model):
    expense_approval = models.ForeignKey(
        "integration.FinanceApprovalRecord",
        on_delete=models.PROTECT,
        related_name="expense_loan_offsets",
    )
    loan_allocation = models.ForeignKey(
        "annotation.CashJournalAllocation", on_delete=models.PROTECT, related_name="expense_offsets"
    )
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    employee_key = models.CharField(max_length=400)
    company_key = models.CharField(max_length=128)
    currency = models.CharField(max_length=3, default="CNY")
    expense_version = models.PositiveIntegerField()
    loan_version = models.PositiveIntegerField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    idempotency_key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    reversed_at = models.DateTimeField(null=True)
    reversed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    reversal_reason = models.CharField(max_length=1000, blank=True)
    reversal_key = models.CharField(max_length=128, blank=True)
    reversal_hash = models.CharField(max_length=64, blank=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="expense_loan_offset_positive"
            ),
            models.CheckConstraint(
                condition=models.Q(currency="CNY"), name="expense_loan_offset_cny"
            ),
            models.UniqueConstraint(
                fields=["actor", "idempotency_key", "loan_allocation"],
                name="expense_loan_offset_request_line_uq",
            ),
            models.UniqueConstraint(
                fields=["reversed_by", "reversal_key"],
                condition=~models.Q(reversal_key=""),
                name="expense_loan_offset_reversal_uq",
            ),
        ]

    def __str__(self):
        return f"ExpenseLoanOffset:{self.pk}"
