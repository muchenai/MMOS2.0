"""PMO invoice instructions: immutable composition, explicit lifecycle and reservations."""

from django.db import models

from .acceptance_groups import ImmutableApprovalFact


class BillingApplication(models.Model):
    company = models.ForeignKey(
        "annotation.CustomerCompany", null=True, blank=True, on_delete=models.PROTECT
    )
    company_confirmed_at = models.DateTimeField(null=True, blank=True)
    company_confirmed_by = models.ForeignKey(
        "iam.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="confirmed_billing_applications",
    )
    company_snapshot = models.JSONField(default=dict, blank=True)
    customer = models.ForeignKey("annotation.Customer", on_delete=models.PROTECT)
    total_amount = models.DecimalField(max_digits=18, decimal_places=2)
    status = models.CharField(max_length=24, default="SUBMITTED")
    version = models.PositiveIntegerField(default=1)
    submitted_by = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    submitted_at = models.DateTimeField(auto_now_add=True)
    reason = models.CharField(max_length=1000, blank=True)
    closed_reason = models.CharField(max_length=1000, blank=True)
    idempotency_key = models.CharField(max_length=64)
    request_hash = models.CharField(max_length=64)
    legacy_group = models.OneToOneField(
        "annotation.AcceptanceApprovalGroup",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="billing_application",
    )
    finance_work_item = models.OneToOneField(
        "annotation.ProjectWorkItem",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="billing_application",
    )

    class Meta:
        permissions = [("manage_billing_applications", "安排和提交开票申请")]
        constraints = [
            models.UniqueConstraint(
                fields=["submitted_by", "idempotency_key"], name="billing_app_actor_key_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(total_amount__gte=0), name="billing_app_total_nonnegative"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    status__in=["SUBMITTED", "RETURNED", "CANCELLED", "INVOICED", "COMPLETED_ZERO"]
                ),
                name="billing_app_status_valid",
            ),
        ]

    def __str__(self):
        return f"BillingApplication:{self.pk}"

    @property
    def company_confirmed(self) -> bool:
        return bool(self.company_confirmed_at and self.company_confirmed_by_id)


class ReservationQuerySet(models.QuerySet):
    def update(self, **kwargs):
        if set(kwargs) != {"active"} or kwargs["active"] is not False:
            raise ValueError("Billing application snapshots are immutable")
        return super().update(**kwargs)

    def delete(self):
        raise ValueError("Billing application members cannot be deleted")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValueError("Billing application snapshots are immutable")


class BillingApplicationMember(models.Model):
    application = models.ForeignKey(
        BillingApplication, on_delete=models.PROTECT, related_name="members"
    )
    batch = models.ForeignKey(
        "annotation.AcceptanceBatch",
        on_delete=models.PROTECT,
        related_name="billing_application_members",
    )
    billing_request = models.ForeignKey(
        "annotation.AcceptanceBillingRequest", on_delete=models.PROTECT
    )
    target_amount = models.DecimalField(max_digits=18, decimal_places=2)
    snapshot = models.JSONField()
    active = models.BooleanField(default=True)
    objects = ReservationQuerySet.as_manager()

    class Meta:
        ordering = ["batch_id"]
        constraints = [
            models.UniqueConstraint(fields=["application", "batch"], name="billing_app_batch_uq"),
            models.UniqueConstraint(
                fields=["batch"],
                condition=models.Q(active=True),
                name="billing_app_active_batch_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(target_amount__gte=0), name="billing_app_member_nonnegative"
            ),
        ]

    def __str__(self):
        return f"BillingApplicationMember:{self.pk}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Billing application snapshots are immutable")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Billing application members cannot be deleted")


class BillingApplicationEvent(ImmutableApprovalFact):
    application = models.ForeignKey(
        BillingApplication, on_delete=models.PROTECT, related_name="history"
    )
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    action = models.CharField(max_length=24)
    reason = models.CharField(max_length=1000, blank=True)
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    idempotency_key = models.CharField(max_length=64)
    request_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="billing_app_event_actor_key_uq"
            )
        ]
