"""CNY settlement records. Posted facts are reversed, never deleted."""

from django.db import models


class SettlementDocument(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    currency = models.CharField(max_length=3, default="CNY", editable=False)
    version = models.PositiveIntegerField(default=1)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    evidence_url = models.URLField(max_length=2000)
    idempotency_key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    reason = models.CharField(max_length=2000, blank=True)
    reversed_by = models.ForeignKey(
        "iam.User", null=True, on_delete=models.PROTECT, related_name="+"
    )
    reversed_at = models.DateTimeField(null=True)
    reversal_evidence_url = models.URLField(max_length=2000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class SettlementInvoice(SettlementDocument):
    billing_application = models.ForeignKey(
        "annotation.BillingApplication",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="invoices",
    )
    company = models.ForeignKey(
        "annotation.CustomerCompany", null=True, blank=True, on_delete=models.PROTECT
    )
    company_snapshot = models.JSONField(default=dict, blank=True)

    project = models.ForeignKey(
        "annotation.Project", null=True, blank=True, on_delete=models.PROTECT
    )
    group = models.ForeignKey(
        "annotation.AcceptanceApprovalGroup",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="invoices",
    )
    invoice_no = models.CharField(max_length=128, unique=True)
    issued_on = models.DateField()
    status = models.CharField(max_length=16, default="ISSUED")
    # Registered but not yet confirmed by finance. The business tolerance is the
    # documented "待开票 -> 已开票" transition; nothing else about it is mutable.
    invoice_file = models.ForeignKey(
        "integration.FileObject",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="settlement_invoices",
    )
    invoice_type = models.CharField(max_length=32, blank=True, default="")
    invoice_serial_number = models.CharField(max_length=128, blank=True, default="")
    quantity = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)
    unit_price = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)
    unit_price_source = models.CharField(max_length=16, blank=True, default="")
    is_tax_inclusive = models.BooleanField(null=True, blank=True)
    is_tax_inclusive_verified = models.BooleanField(default=False)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    net_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    tax_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    confirmed_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        permissions = [
            ("view_settlement", "查看开票回款进度"),
            ("manage_settlement", "登记和更正发票"),
            ("record_receipt", "登记和分配回款"),
            ("view_settlement_invoice", "查看发票台账"),
            ("create_settlement_invoice", "登记发票"),
            ("reverse_settlement_invoice", "冲销发票"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    project__isnull=False, group__isnull=True, billing_application__isnull=True
                )
                | models.Q(
                    project__isnull=True, group__isnull=False, billing_application__isnull=True
                )
                | models.Q(
                    project__isnull=True, group__isnull=True, billing_application__isnull=False
                ),
                name="settlement_invoice_source_exactly_one",
            ),
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="settlement_invoice_actor_key_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="settlement_invoice_positive"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["ISSUED", "REVERSED"]),
                name="settlement_invoice_status",
            ),
            models.CheckConstraint(
                condition=models.Q(currency="CNY"), name="settlement_invoice_cny"
            ),
            models.CheckConstraint(
                condition=models.Q(tax_rate__isnull=True)
                | models.Q(tax_rate__gte=0, tax_rate__lte=100),
                name="settlement_invoice_tax_rate_range",
            ),
        ]


class InvoiceAllocation(models.Model):
    invoice = models.ForeignKey(
        SettlementInvoice, on_delete=models.PROTECT, related_name="allocations"
    )
    batch = models.ForeignKey(
        "annotation.AcceptanceBatch", on_delete=models.PROTECT, related_name="invoice_allocations"
    )
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    customer_full_name = models.CharField(max_length=200, blank=True, default="")
    taxpayer_id = models.CharField(max_length=64, blank=True, default="")
    invoice_project_name = models.CharField(max_length=200, blank=True, default="")
    tax_classification_code = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["invoice", "batch"], name="settlement_invoice_batch_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="settlement_invoice_line_positive"
            ),
        ]

    def __str__(self):
        return f"InvoiceAllocation:{self.pk}"


class SettlementReceivable(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    batch = models.ForeignKey("annotation.AcceptanceBatch", on_delete=models.PROTECT)
    invoice_allocation = models.OneToOneField(
        InvoiceAllocation, on_delete=models.PROTECT, related_name="receivable"
    )
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    due_date = models.DateField(null=True, blank=True)

    class Meta:
        permissions = [("view_settlement_receivable", "查看应收台账")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="settlement_receivable_positive"
            )
        ]

    def __str__(self):
        return f"SettlementReceivable:{self.pk}"


class SettlementReceipt(SettlementDocument):
    cash_entry = models.ForeignKey(
        "annotation.CashJournalEntry",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="receipt_projections",
    )
    source_kind = models.CharField(
        max_length=32,
        default="BANK_RECEIPT",
        choices=[("BANK_RECEIPT", "银行到账"), ("INTERNAL_TRANSFER", "内部转预收")],
    )
    received_on = models.DateField()
    reference = models.CharField(max_length=128)
    status = models.CharField(max_length=16, default="POSTED")

    class Meta:
        permissions = [
            ("view_settlement_receipt", "查看回款台账"),
            ("create_settlement_receipt", "登记回款"),
            ("allocate_settlement_receipt", "分配回款"),
            ("reverse_settlement_receipt", "冲销回款"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["cash_entry", "project"],
                condition=models.Q(cash_entry__isnull=False),
                name="receipt_cash_project_uq",
            ),
            models.UniqueConstraint(
                fields=["project", "reference"], name="settlement_receipt_reference_uq"
            ),
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="settlement_receipt_actor_key_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="settlement_receipt_positive"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["POSTED", "REVERSED"]),
                name="settlement_receipt_status",
            ),
            models.CheckConstraint(
                condition=models.Q(currency="CNY"), name="settlement_receipt_cny"
            ),
        ]


class ReceiptAllocation(models.Model):
    receipt = models.ForeignKey(
        SettlementReceipt, on_delete=models.PROTECT, related_name="allocations"
    )
    receivable = models.ForeignKey(
        SettlementReceivable, on_delete=models.PROTECT, related_name="receipt_allocations"
    )
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    status = models.CharField(max_length=16, default="POSTED")
    version = models.PositiveIntegerField(default=1)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    reason = models.CharField(max_length=2000, blank=True)
    evidence_url = models.URLField(max_length=2000, blank=True)
    reversed_by = models.ForeignKey(
        "iam.User", null=True, on_delete=models.PROTECT, related_name="+"
    )
    reversed_at = models.DateTimeField(null=True)

    class Meta:
        permissions = [("reverse_settlement_allocation", "冲销回款分配")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="settlement_receipt_line_positive"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["POSTED", "REVERSED"]),
                name="settlement_receipt_line_status",
            ),
        ]

    def __str__(self):
        return f"ReceiptAllocation:{self.pk}"
