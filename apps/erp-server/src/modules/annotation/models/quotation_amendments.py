"""Amendment proposals and append-only evidence of monetary corrections."""

from django.db import models

from .acceptance import ImmutableAcceptanceEvents


class FrozenQuotationPayloads(models.QuerySet):
    def _guard_fields(self, fields):
        frozen = set(self.model.frozen_fields)
        frozen |= {name.removesuffix("_id") for name in frozen if name.endswith("_id")}
        if set(fields) & frozen:
            raise ValueError("Quotation snapshots are immutable")

    def update(self, **kwargs):
        self._guard_fields(kwargs)
        return super().update(**kwargs)

    def bulk_update(self, objs, fields, batch_size=None):
        self._guard_fields(fields)
        return super().bulk_update(objs, fields, batch_size=batch_size)

    def delete(self):
        raise ValueError("Quotation records cannot be deleted")


def check_frozen_snapshot(row):
    if not row._state.adding:
        original = type(row).objects.values(*row.frozen_fields).get(pk=row.pk)
        if any(original[key] != getattr(row, key) for key in row.frozen_fields):
            raise ValueError("Quotation snapshots are immutable")


class QuotationAmendment(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    quote = models.ForeignKey("annotation.ProjectQuote", on_delete=models.PROTECT)
    base_version = models.PositiveIntegerField()
    version = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=16, default="SUBMITTED")
    before = models.JSONField()
    after = models.JSONField()
    history = models.JSONField(default=list)
    preview_fingerprint = models.CharField(max_length=64)
    reason = models.TextField()
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    reviewer = models.ForeignKey("iam.User", null=True, on_delete=models.PROTECT, related_name="+")
    review_reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True)
    idempotency_key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    response_snapshot = models.JSONField(default=dict)
    objects = FrozenQuotationPayloads.as_manager()
    frozen_fields = (
        "project_id",
        "quote_id",
        "base_version",
        "before",
        "after",
        "history",
        "preview_fingerprint",
        "reason",
        "actor_id",
        "idempotency_key",
        "request_hash",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["project"],
                condition=models.Q(status="SUBMITTED"),
                name="quote_amend_pending_project_uq",
            ),
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="quote_amend_actor_key_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    status__in=["SUBMITTED", "APPLIED", "RETURNED", "WITHDRAWN", "TERMINATED"]
                ),
                name="quote_amend_status_valid",
            ),
        ]

    def __str__(self):
        return f"QuotationAmendment:{self.pk}"

    def save(self, *args, **kwargs):
        check_frozen_snapshot(self)
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Quotation records cannot be deleted")


class QuotationAdjustment(models.Model):
    amendment = models.ForeignKey(QuotationAmendment, on_delete=models.PROTECT)
    batch = models.ForeignKey("annotation.AcceptanceBatch", on_delete=models.PROTECT)
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    before = models.JSONField()
    target_amount = models.DecimalField(max_digits=18, decimal_places=2)
    status = models.CharField(max_length=16, default="OPEN")
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    objects = FrozenQuotationPayloads.as_manager()
    frozen_fields = ("amendment_id", "project_id", "batch_id", "before", "target_amount")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["batch"],
                condition=models.Q(status="OPEN"),
                name="quote_adjust_open_batch_uq",
            ),
            models.UniqueConstraint(
                fields=["amendment", "batch"], name="quote_adjust_amend_batch_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(target_amount__gte=0), name="quote_adjust_target_nonnegative"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["OPEN", "RESOLVED", "SUPERSEDED"]),
                name="quote_adjust_status_valid",
            ),
        ]

    def __str__(self):
        return f"QuotationAdjustment:{self.pk}"

    def save(self, *args, **kwargs):
        check_frozen_snapshot(self)
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Quotation records cannot be deleted")


class QuotationAdjustmentResolution(models.Model):
    adjustment = models.ForeignKey(
        QuotationAdjustment, on_delete=models.PROTECT, related_name="resolutions"
    )
    method = models.CharField(max_length=32)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    receipt = models.ForeignKey(
        "annotation.SettlementReceipt",
        null=True,
        on_delete=models.PROTECT,
        related_name="outgoing_adjustments",
    )
    target_receipt = models.OneToOneField(
        "annotation.SettlementReceipt",
        null=True,
        on_delete=models.PROTECT,
        related_name="incoming_transfer",
    )
    evidence_url = models.URLField(max_length=2000)
    reference = models.CharField(max_length=128, unique=True)
    reason = models.TextField()
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    idempotency_key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    facts = models.JSONField()
    objects = ImmutableAcceptanceEvents.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="quote_resolution_actor_key_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    method="RECONCILE", amount=0, receipt__isnull=True, target_receipt__isnull=True
                )
                | models.Q(
                    method="REFUND",
                    amount__gt=0,
                    receipt__isnull=False,
                    target_receipt__isnull=True,
                )
                | models.Q(
                    method="TRANSFER_ADVANCE",
                    amount__gt=0,
                    receipt__isnull=False,
                    target_receipt__isnull=False,
                ),
                name="quote_resolution_method_valid",
            ),
        ]

    def __str__(self):
        return f"QuotationAdjustmentResolution:{self.pk}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Adjustment resolutions are immutable")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Adjustment resolutions are immutable")
