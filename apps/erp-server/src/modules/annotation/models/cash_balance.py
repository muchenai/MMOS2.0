"""Single-company CNY opening evidence. No accounts and no duplicate cash facts."""

from django.conf import settings
from django.db import models


class CashBook(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    version = models.PositiveBigIntegerField(default=0)
    archived_through_entry_id = models.PositiveBigIntegerField(default=0)
    opening_version = models.PositiveIntegerField(default=0)
    opening_date = models.DateField(null=True)
    opening_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(id=1), name="cash_book_singleton")]
        permissions = [
            ("view_cash_balance", "查看公司总余额"),
            ("confirm_cash_opening", "确认公司资金期初"),
            ("correct_cash_opening", "更正公司资金期初"),
            ("review_cash_history", "核对历史资金流水"),
            ("correct_cash_entry", "更正资金流水"),
            ("reconcile_cash_balance", "核对公司资金余额"),
        ]

    def __str__(self):
        return f"CashBook:{self.version}"


class CashOpeningRevision(models.Model):
    book = models.ForeignKey(CashBook, on_delete=models.PROTECT, related_name="opening_history")
    version = models.PositiveIntegerField()
    book_version = models.PositiveBigIntegerField()
    opening_date = models.DateField()
    opening_amount = models.DecimalField(max_digits=18, decimal_places=2)
    reason = models.CharField(max_length=1000, blank=True)
    evidence_reference = models.CharField(max_length=1000)
    source_digest = models.CharField(max_length=64)
    source_summary = models.JSONField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["book", "version"], name="cash_opening_version_uq"),
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="cash_opening_actor_key_uq"
            ),
        ]

    def __str__(self):
        return f"CashOpeningRevision:{self.version}"


class CashReconciliation(models.Model):
    as_of_date = models.DateField()
    actual_balance = models.DecimalField(max_digits=18, decimal_places=2)
    system_balance = models.DecimalField(max_digits=18, decimal_places=2)
    difference = models.DecimalField(max_digits=18, decimal_places=2)
    book_version = models.PositiveBigIntegerField()
    reason = models.CharField(max_length=1000)
    evidence_reference = models.CharField(max_length=1000)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="cash_reconciliation_actor_key_uq"
            )
        ]

    def __str__(self):
        return f"CashReconciliation:{self.pk}"
