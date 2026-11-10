"""Approved acceptance facts are immutable; finance delivery has its own lifecycle."""

from django.db import models

from .acceptance import ImmutableAcceptanceEvents


class ImmutableApprovalFact(models.Model):
    objects = ImmutableAcceptanceEvents.as_manager()

    class Meta:
        abstract = True

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Acceptance approval facts are immutable")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Acceptance approval facts are immutable")


class AcceptanceApprovalGroup(ImmutableApprovalFact):
    company = models.ForeignKey(
        "annotation.CustomerCompany", null=True, blank=True, on_delete=models.PROTECT
    )
    company_snapshot = models.JSONField(default=dict, blank=True)

    customer = models.ForeignKey("annotation.Customer", on_delete=models.PROTECT)
    total_amount = models.DecimalField(max_digits=18, decimal_places=2)
    approved_by = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    approved_at = models.DateTimeField()
    idempotency_key = models.CharField(max_length=64)
    request_hash = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["approved_by", "idempotency_key"], name="acceptance_group_actor_key_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(total_amount__gte=0), name="acceptance_group_amount_nonneg"
            ),
        ]


class AcceptanceApprovalMember(ImmutableApprovalFact):
    group = models.ForeignKey(
        AcceptanceApprovalGroup, on_delete=models.PROTECT, related_name="members"
    )
    batch = models.OneToOneField(
        "annotation.AcceptanceBatch", on_delete=models.PROTECT, related_name="approval_group_member"
    )
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    snapshot = models.JSONField()
    source_event = models.ForeignKey("annotation.AcceptanceEvent", on_delete=models.PROTECT)

    class Meta:
        ordering = ["batch_id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gte=0), name="acceptance_member_amount_nonneg"
            )
        ]


class AcceptanceGroupHandoff(models.Model):
    group = models.OneToOneField(
        AcceptanceApprovalGroup, on_delete=models.PROTECT, related_name="handoff"
    )
    status = models.CharField(max_length=16, default="PENDING")
    error_code = models.CharField(max_length=64, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    finance_work_item = models.OneToOneField(
        "annotation.ProjectWorkItem",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="acceptance_handoff",
    )
    exception_work_item = models.OneToOneField(
        "annotation.ProjectWorkItem",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="acceptance_exception",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["PENDING", "READY", "FAILED"]),
                name="acceptance_handoff_status_valid",
            )
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class AcceptanceGroupHandoffAttempt(ImmutableApprovalFact):
    handoff = models.ForeignKey(
        AcceptanceGroupHandoff, on_delete=models.PROTECT, related_name="history"
    )
    actor = models.ForeignKey("iam.User", null=True, on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=64)
    status = models.CharField(max_length=16)
    error_code = models.CharField(max_length=64, blank=True)
    attempted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["handoff", "idempotency_key"], name="acceptance_handoff_attempt_key_uq"
            )
        ]
