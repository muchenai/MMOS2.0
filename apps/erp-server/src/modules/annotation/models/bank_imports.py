"""Immutable imported evidence is separate from cash effects and command identities."""

from django.conf import settings
from django.db import models


class BankImportBatch(models.Model):
    account = models.ForeignKey(
        "annotation.BankAccount", on_delete=models.PROTECT, related_name="bank_import_batches"
    )
    PARSER_REVISION = 2
    parser_revision = models.PositiveSmallIntegerField(default=PARSER_REVISION)
    file_hash = models.CharField(max_length=64)
    source_path = models.CharField(max_length=1000)
    original_name = models.CharField(max_length=255)
    format = models.CharField(max_length=12)
    status = models.CharField(max_length=12, default="PREVIEW")
    version = models.PositiveIntegerField(default=1)
    warnings = models.JSONField(default=list)
    completeness_pending = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    cancel_reason = models.CharField(max_length=1000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True)
    cancelled_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["account", "file_hash"],
                condition=~models.Q(status="CANCELLED"),
                name="bank_import_active_file_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["PREVIEW", "CONFIRMED", "CANCELLED"]),
                name="bank_import_status",
            ),
        ]

    def __str__(self):
        return f"BankImportBatch:{self.pk}"


class BankImportRow(models.Model):
    batch = models.ForeignKey(BankImportBatch, on_delete=models.PROTECT, related_name="rows")
    row_number = models.PositiveIntegerField()
    raw = models.JSONField()
    transaction_at = models.DateTimeField(null=True)
    has_time = models.BooleanField(null=True)
    system_balance = models.DecimalField(max_digits=18, decimal_places=2, null=True)
    income = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    expense = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    bank_balance = models.DecimalField(max_digits=18, decimal_places=2, null=True)
    counterparty_name = models.CharField(max_length=200, blank=True)
    counterparty_account = models.CharField(max_length=100, blank=True)
    summary = models.CharField(max_length=1000, blank=True)
    bank_reference = models.CharField(max_length=200, blank=True)
    reliable_reference = models.CharField(max_length=200, blank=True)
    fingerprint = models.CharField(max_length=64, blank=True, db_index=True)
    status = models.CharField(max_length=12, default="READY")
    message = models.CharField(max_length=1000, blank=True)
    entry = models.ForeignKey(
        "annotation.CashJournalEntry",
        null=True,
        on_delete=models.PROTECT,
        related_name="bank_import_rows",
    )
    decision = models.CharField(max_length=8, blank=True)
    decision_reason = models.CharField(max_length=1000, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["batch", "row_number"], name="bank_import_row_number_uq"
            ),
            models.UniqueConstraint(
                fields=["entry"],
                condition=models.Q(status__in=["POSTED", "MATCHED"]),
                name="bank_import_linked_entry_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    status__in=[
                        "READY",
                        "ERROR",
                        "CONFLICT",
                        "DUPLICATE",
                        "SUSPECT",
                        "POSTED",
                        "MATCHED",
                        "SKIPPED",
                        "CANCELLED",
                    ]
                ),
                name="bank_import_row_status",
            ),
        ]

    def __str__(self):
        return f"BankImportRow:{self.pk}"


class BankImportIdentity(models.Model):
    """Reliable bank identity remains reserved after cancellation; raw rows may repeat."""

    account = models.ForeignKey("annotation.BankAccount", on_delete=models.PROTECT)
    reference = models.CharField(max_length=220)
    fingerprint = models.CharField(max_length=64)
    row = models.OneToOneField(BankImportRow, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["account", "reference"], name="bank_import_identity_uq")
        ]

    def __str__(self):
        return f"BankImportIdentity:{self.pk}"


class BankImportOperation(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    batch = models.ForeignKey(BankImportBatch, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="bank_import_operation_uq"
            )
        ]

    def __str__(self):
        return f"BankImportOperation:{self.pk}"
