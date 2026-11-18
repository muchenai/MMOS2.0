"""Independent cash facts. Corrections retain revisions; voiding never deletes facts."""

import uuid

from django.conf import settings
from django.db import models


class CashJournalEntry(models.Model):
    bank_account = models.ForeignKey(
        "annotation.BankAccount",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cash_entries",
    )
    # Only used for historical rows without a bank account; never inferred from text.
    legacy_funds_kind = models.CharField(
        max_length=12,
        default="UNASSIGNED",
        choices=[("UNASSIGNED", "待归属"), ("CASH", "现金"), ("PLATFORM", "支付平台")],
    )
    purpose = models.CharField(max_length=32, default="BUSINESS")
    evidence_reference = models.CharField(max_length=1000, blank=True)
    transaction_reference = models.CharField(max_length=200, blank=True)
    reference_scope = models.CharField(max_length=200, blank=True)
    original_entry = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="returns"
    )
    business_date = models.DateField(db_index=True)
    payer = models.CharField(max_length=200, blank=True)
    summary = models.CharField(max_length=1000)
    income = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    expense = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    is_opening = models.BooleanField(default=False)
    remarks = models.TextField(blank=True)
    status = models.CharField(max_length=8, default="ACTIVE")
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    idempotency_key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    source_kind = models.CharField(max_length=24, default="LEGACY")
    inclusion_state = models.CharField(max_length=16, default="PENDING_REVIEW", db_index=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["reference_scope", "transaction_reference"],
                condition=~models.Q(transaction_reference="") & models.Q(status="ACTIVE"),
                name="cash_transaction_reference_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(inclusion_state__in=["PENDING_REVIEW", "POSTED", "EXCLUDED"]),
                name="cash_journal_inclusion",
            ),
            models.UniqueConstraint(
                fields=["created_by", "idempotency_key"], name="cash_journal_actor_key_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(income__gte=0, expense__gte=0), name="cash_journal_nonnegative"
            ),
            models.CheckConstraint(
                condition=models.Q(income=0) | models.Q(expense=0),
                name="cash_journal_single_direction",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["ACTIVE", "VOIDED"]), name="cash_journal_status"
            ),
        ]

    def __str__(self):
        return f"CashJournalEntry:{self.pk}"


class CashJournalAllocation(models.Model):
    is_active = models.BooleanField(default=True, db_index=True)

    return_of = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="cash_returns"
    )
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    entry = models.ForeignKey(
        CashJournalEntry, on_delete=models.PROTECT, related_name="allocations"
    )
    category = models.CharField(max_length=200, blank=True)
    object_key = models.CharField(max_length=300, blank=True)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    receivable = models.ForeignKey(
        "annotation.SettlementReceivable",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cash_allocations",
    )
    finance_approval = models.ForeignKey(
        "integration.FinanceApprovalRecord",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cash_allocations",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(receivable__isnull=False, finance_approval__isnull=False),
                name="cash_allocation_at_most_one_target",
            ),
        ]

    def __str__(self):
        return f"CashJournalAllocation:{self.pk}"


class CashJournalRevision(models.Model):
    entry = models.ForeignKey(CashJournalEntry, on_delete=models.PROTECT, related_name="revisions")
    version = models.PositiveIntegerField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    action = models.CharField(max_length=16)
    reason = models.CharField(max_length=1000, blank=True)
    snapshot = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["entry", "version"], name="cash_journal_revision_uq")
        ]

    def __str__(self):
        return f"CashJournalRevision:{self.entry_id}/{self.version}"


class CashJournalOperation(models.Model):
    """Command identities survive retries without guessing bank-payment identity."""

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    entry = models.ForeignKey(CashJournalEntry, null=True, on_delete=models.PROTECT)
    invoice = models.ForeignKey(
        "annotation.SettlementInvoice",
        null=True,
        on_delete=models.PROTECT,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="cash_operation_actor_key_uq"
            ),
        ]

    def __str__(self):
        return f"CashJournalOperation:{self.pk}"
