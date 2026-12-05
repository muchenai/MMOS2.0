"""Numbered acceptance batches; historical ProjectAcceptance remains isolated."""

from django.db import models


class AcceptanceStatus(models.TextChoices):
    DRAFT = "DRAFT", "草稿"
    SUBMITTED = "SUBMITTED", "待内部审核"
    INTERNAL_APPROVED = "INTERNAL_APPROVED", "待客户确认"
    NEEDS_CHANGES = "NEEDS_CHANGES", "待修改"
    ACCEPTED = "ACCEPTED", "客户已验收"
    VOIDED = "VOIDED", "已作废"
    WITHDRAWN = "WITHDRAWN", "已撤回"
    PROCESSING = "PROCESSING", "待财务交接"


class AcceptanceBatch(models.Model):
    company = models.ForeignKey(
        "annotation.CustomerCompany", null=True, blank=True, on_delete=models.PROTECT
    )
    company_snapshot = models.JSONField(default=dict, blank=True)

    project = models.ForeignKey(
        "annotation.Project", on_delete=models.PROTECT, related_name="acceptance_batches"
    )
    sequence = models.PositiveIntegerField()
    title = models.CharField(max_length=200)
    delivery_scope = models.TextField()
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    tax_basis = models.CharField(max_length=9, null=True, blank=True)
    tax_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    tax_confirmed_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    tax_confirmed_at = models.DateTimeField(null=True, blank=True)
    material_url = models.URLField(max_length=2000, blank=True)
    is_final = models.BooleanField(default=False)
    status = models.CharField(
        max_length=32, choices=AcceptanceStatus.choices, default=AcceptanceStatus.DRAFT
    )
    version = models.PositiveIntegerField(default=1)
    quotation_amended = models.BooleanField(default=False)
    submission_number = models.PositiveIntegerField(default=0)
    evidence_url = models.URLField(max_length=2000, blank=True)
    confirmed_on = models.DateField(null=True, blank=True)
    recorded_by = models.ForeignKey(
        "iam.User", on_delete=models.PROTECT, related_name="acceptance_batches"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    workflow_version = models.PositiveSmallIntegerField(default=1)
    acceptance_no = models.CharField(max_length=10, null=True, blank=True, unique=True)
    period_start = models.DateField(null=True, blank=True)
    period_end = models.DateField(null=True, blank=True)
    quantity_description = models.TextField(blank=True)
    evidence_file = models.ForeignKey(
        "integration.FileObject",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="acceptance_evidence",
    )
    acceptance_file = models.ForeignKey(
        "integration.FileObject",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="acceptance_documents",
    )
    acceptance_url = models.URLField(max_length=2000, blank=True)
    remarks = models.TextField(blank=True)
    submitted_by = models.ForeignKey(
        "iam.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="submitted_acceptances",
    )
    submitted_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        "iam.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="approved_acceptances",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    effective_at = models.DateTimeField(null=True, blank=True)
    updated_by = models.ForeignKey(
        "iam.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="updated_acceptances",
    )
    billing_error_code = models.CharField(max_length=64, blank=True)
    creation_key = models.CharField(max_length=64, blank=True, default="")
    creation_hash = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        db_table = "acceptance_batch"
        permissions = [
            ("view_acceptance", "查看验收"),
            ("create_acceptance", "新建验收"),
            ("edit_acceptance", "编辑验收"),
            ("submit_acceptance", "提交验收"),
            ("approve_acceptance", "内部审核通过"),
            ("return_acceptance", "内部审核退回"),
            ("confirm_acceptance", "登记客户通过"),
            ("return_customer_acceptance", "登记客户退回"),
            ("void_acceptance", "作废验收"),
            ("view_acceptance_history", "查看验收历史"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(tax_basis__isnull=True, tax_amount__isnull=True)
                    | (
                        models.Q(tax_basis__isnull=False, tax_basis="EXCLUSIVE")
                        & (models.Q(tax_amount__isnull=True) | models.Q(tax_amount__gte=0))
                    )
                    | (
                        models.Q(
                            tax_basis__isnull=False,
                            tax_basis="INCLUSIVE",
                            tax_amount__isnull=False,
                            tax_amount__gte=0,
                        )
                        & (
                            models.Q(tax_amount__lt=models.F("amount"))
                            | models.Q(amount=0, tax_amount=0)
                        )
                    )
                ),
                name="acceptance_tax_basis_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(tax_confirmed_by__isnull=True, tax_confirmed_at__isnull=True)
                | models.Q(
                    tax_confirmed_by__isnull=False,
                    tax_confirmed_at__isnull=False,
                    tax_basis__isnull=False,
                ),
                name="acceptance_tax_confirmation_valid",
            ),
            models.UniqueConstraint(
                fields=["recorded_by", "creation_key"],
                condition=~models.Q(creation_key=""),
                name="acceptance_actor_creation_key_uq",
            ),
            models.UniqueConstraint(
                fields=["project", "sequence"], name="acceptance_project_sequence_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(workflow_version=1, amount__gt=0)
                | models.Q(workflow_version=2, amount__gte=0)
                | models.Q(quotation_amended=True, amount__gte=0),
                name="acceptance_amount_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(workflow_version__in=[1, 2]),
                name="acceptance_workflow_version_valid",
            ),
        ]

    def __str__(self):
        return f"AcceptanceBatch:{self.pk}"


class ImmutableAcceptanceEvents(models.QuerySet):
    def update(self, **kwargs):
        raise ValueError("Acceptance events are immutable")

    def delete(self):
        raise ValueError("Acceptance events are immutable")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValueError("Acceptance events are immutable")


class AcceptanceEvent(models.Model):
    batch = models.ForeignKey(AcceptanceBatch, on_delete=models.PROTECT, related_name="events")
    action = models.CharField(max_length=32)
    reason = models.TextField(blank=True)
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    recorded_by = models.ForeignKey(
        "iam.User", on_delete=models.PROTECT, related_name="acceptance_events"
    )
    recorded_at = models.DateTimeField(auto_now_add=True)
    objects = ImmutableAcceptanceEvents.as_manager()

    class Meta:
        db_table = "acceptance_event"
        ordering = ["id"]

    def __str__(self):
        return f"AcceptanceEvent:{self.pk}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Acceptance events are immutable")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Acceptance events are immutable")


class AcceptanceNumberSequence(models.Model):
    month_key = models.CharField(max_length=6, unique=True)
    value = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "acceptance_number_sequence"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(value__lte=999999), name="acceptance_sequence_six_digits"
            ),
            models.CheckConstraint(
                condition=models.Q(month_key__regex=r"^[0-9]{4}(0[1-9]|1[0-2])$"),
                name="acceptance_sequence_month_valid",
            ),
        ]

    def __str__(self):
        return f"AcceptanceNumberSequence:{self.pk}"
