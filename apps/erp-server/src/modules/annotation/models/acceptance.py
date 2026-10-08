"""Numbered acceptance batches; historical ProjectAcceptance remains isolated."""

from django.db import models


class AcceptanceStatus(models.TextChoices):
    DRAFT = "DRAFT", "草稿"
    SUBMITTED = "SUBMITTED", "待内部审核"
    INTERNAL_APPROVED = "INTERNAL_APPROVED", "待客户确认"
    NEEDS_CHANGES = "NEEDS_CHANGES", "待修改"
    ACCEPTED = "ACCEPTED", "客户已验收"
    VOIDED = "VOIDED", "已作废"


class AcceptanceBatch(models.Model):
    project = models.ForeignKey(
        "annotation.Project", on_delete=models.PROTECT, related_name="acceptance_batches"
    )
    sequence = models.PositiveIntegerField()
    title = models.CharField(max_length=200)
    delivery_scope = models.TextField()
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    material_url = models.URLField(max_length=2000, blank=True)
    is_final = models.BooleanField(default=False)
    status = models.CharField(
        max_length=32, choices=AcceptanceStatus.choices, default=AcceptanceStatus.DRAFT
    )
    version = models.PositiveIntegerField(default=1)
    submission_number = models.PositiveIntegerField(default=0)
    evidence_url = models.URLField(max_length=2000, blank=True)
    confirmed_on = models.DateField(null=True, blank=True)
    recorded_by = models.ForeignKey(
        "iam.User", on_delete=models.PROTECT, related_name="acceptance_batches"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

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
            models.UniqueConstraint(
                fields=["project", "sequence"], name="acceptance_project_sequence_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="acceptance_amount_positive"
            ),
        ]

    def __str__(self):
        return f"AcceptanceBatch:{self.pk}"


class ImmutableAcceptanceEvents(models.QuerySet):
    def update(self, **kwargs):
        raise ValueError("Acceptance events are immutable")

    def delete(self):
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
