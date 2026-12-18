"""Company bank identities and audited account commands; cash remains in the journal."""

from django.conf import settings
from django.db import models


class Bank(models.Model):
    name = models.CharField(max_length=200, unique=True)
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)

    def __str__(self):
        return f"Bank:{self.pk}"


class BankAccount(models.Model):
    # 历史账户在财务明确指定所属主体前，不参与内部转账。
    company = models.ForeignKey(
        "payroll.PayrollEntity", null=True, blank=True, on_delete=models.PROTECT
    )
    bank = models.ForeignKey(Bank, on_delete=models.PROTECT, related_name="accounts")
    name = models.CharField(max_length=200)
    holder_name = models.CharField(max_length=200)
    branch_name = models.CharField(max_length=300, blank=True)
    account_number = models.CharField(max_length=100)
    currency = models.CharField(max_length=3, default="CNY")
    status = models.CharField(max_length=10, default="ACTIVE")
    version = models.PositiveIntegerField(default=1)
    opening_date = models.DateField(null=True, blank=True)
    opening_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    opening_version = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        permissions = [
            ("view_bank_accounts", "查看银行账户"),
            ("manage_banks", "维护银行机构"),
            ("manage_bank_accounts", "维护银行账户"),
            ("confirm_bank_opening", "确认账户期初"),
            ("import_bank_statements", "预览银行流水"),
            ("post_bank_statements", "入账银行流水"),
            ("match_bank_statements", "关联银行流水"),
            ("reconcile_bank_accounts", "核对银行余额"),
            ("cancel_bank_imports", "撤销银行导入"),
            ("view_bank_sources", "查看银行原件"),
            ("manage_bank_transfers", "管理内部转账"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["bank", "account_number"], name="bank_account_identity_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["ACTIVE", "DISABLED", "CLOSED"]),
                name="bank_account_status",
            ),
            models.CheckConstraint(condition=models.Q(currency="CNY"), name="bank_account_cny"),
        ]

    def __str__(self):
        return f"BankAccount:{self.pk}"


class BankAccountOpeningRevision(models.Model):
    account = models.ForeignKey(
        BankAccount, on_delete=models.PROTECT, related_name="opening_revisions"
    )
    version = models.PositiveIntegerField()
    opening_date = models.DateField()
    opening_amount = models.DecimalField(max_digits=18, decimal_places=2)
    reason = models.CharField(max_length=1000)
    evidence_reference = models.CharField(max_length=1000)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["account", "version"], name="bank_opening_revision_uq")
        ]

    def __str__(self):
        return f"BankAccountOpeningRevision:{self.pk}"


class BankAccountMode(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    opening_date = models.DateField(null=True, blank=True)
    version = models.PositiveIntegerField(default=0)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    reason = models.CharField(max_length=1000, blank=True)
    evidence_reference = models.CharField(max_length=1000, blank=True)

    def __str__(self):
        return f"BankAccountMode:{self.pk}"


class BankReconciliation(models.Model):
    account = models.ForeignKey(
        BankAccount, on_delete=models.PROTECT, related_name="reconciliations"
    )
    as_of_date = models.DateField()
    actual_balance = models.DecimalField(max_digits=18, decimal_places=2)
    system_balance = models.DecimalField(max_digits=18, decimal_places=2)
    difference = models.DecimalField(max_digits=18, decimal_places=2)
    account_version = models.PositiveIntegerField()
    ledger_digest = models.CharField(max_length=64)
    reason = models.CharField(max_length=1000)
    evidence_reference = models.CharField(max_length=1000)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"BankReconciliation:{self.pk}"


class BankTransfer(models.Model):
    outgoing_entry = models.ForeignKey(
        "annotation.CashJournalEntry",
        on_delete=models.PROTECT,
        related_name="outgoing_bank_transfers",
    )
    incoming_entry = models.ForeignKey(
        "annotation.CashJournalEntry",
        on_delete=models.PROTECT,
        related_name="incoming_bank_transfers",
    )
    status = models.CharField(max_length=10, default="ACTIVE")
    version = models.PositiveIntegerField(default=1)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.CharField(max_length=1000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["outgoing_entry"],
                condition=models.Q(status="ACTIVE"),
                name="bank_transfer_outgoing_uq",
            ),
            models.UniqueConstraint(
                fields=["incoming_entry"],
                condition=models.Q(status="ACTIVE"),
                name="bank_transfer_incoming_uq",
            ),
        ]

    def __str__(self):
        return f"BankTransfer:{self.pk}"


class BankOperation(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    result = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="bank_operation_actor_key_uq"
            )
        ]

    def __str__(self):
        return f"BankOperation:{self.pk}"


class BankTransferIntent(models.Model):
    entry = models.ForeignKey(
        "annotation.CashJournalEntry",
        on_delete=models.PROTECT,
        related_name="bank_transfer_intents",
    )
    target_account = models.ForeignKey(BankAccount, on_delete=models.PROTECT)
    transfer = models.ForeignKey(BankTransfer, null=True, on_delete=models.PROTECT)
    status = models.CharField(max_length=10, default="ACTIVE")
    version = models.PositiveIntegerField(default=1)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.CharField(max_length=1000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["entry"],
                condition=models.Q(status="ACTIVE"),
                name="bank_transfer_intent_entry_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["ACTIVE", "PAIRED", "CANCELLED"]),
                name="bank_transfer_intent_status",
            ),
        ]

    def __str__(self):
        return f"BankTransferIntent:{self.pk}"
