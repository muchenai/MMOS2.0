from django.conf import settings
from django.db import models


class ImmutableEvents(models.QuerySet):
    def update(self, **kwargs):
        raise ValueError("Business operations are immutable")

    def delete(self):
        raise ValueError("Business operations are immutable")


class BusinessOperation(models.Model):
    event_id = models.UUIDField(null=True, unique=True)
    actor_person_id = models.BigIntegerField(null=True)
    actor_name_snapshot = models.CharField(max_length=255, blank=True)
    on_behalf_of_person_id = models.BigIntegerField(null=True, db_index=True)
    on_behalf_of_name_snapshot = models.CharField(max_length=255, blank=True)
    acting_mode = models.CharField(max_length=32, blank=True)
    delegation_basis = models.JSONField(default=dict, blank=True)
    domain = models.CharField(max_length=32, blank=True)
    channel = models.CharField(max_length=24, blank=True)
    job_name = models.CharField(max_length=255, blank=True)
    job_id = models.CharField(max_length=100, blank=True)
    project_id = models.BigIntegerField(null=True, db_index=True)
    application_id = models.BigIntegerField(null=True, db_index=True)
    round = models.PositiveIntegerField(null=True)
    object_label_snapshot = models.CharField(max_length=255, blank=True)
    action_label_zh = models.CharField(max_length=128, blank=True)
    changed_fields = models.JSONField(default=list, blank=True)
    summary_text = models.CharField(max_length=512, blank=True)

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True)
    action = models.CharField(max_length=64)
    object_type = models.CharField(max_length=32)
    object_id = models.BigIntegerField()
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    reason = models.CharField(max_length=1000, blank=True)
    request_id = models.UUIDField(null=True)
    command_id = models.CharField(max_length=100, blank=True)
    execution_id = models.UUIDField(null=True)
    grant_id = models.UUIDField(null=True)
    client_source = models.CharField(max_length=16, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    objects = ImmutableEvents.as_manager()

    class Meta:
        permissions = [("export_businessoperation", "导出业务操作审计")]
        indexes = [
            models.Index(fields=["object_type", "object_id", "id"], name="business_object_idx")
        ]

    def __str__(self):
        return f"BusinessOperation:{self.pk}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Business operations are immutable")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Business operations are immutable")


class OperationDelivery(models.Model):
    """Receipts are mutable, business facts are not. One row per event/recipient/channel."""

    operation = models.ForeignKey(
        BusinessOperation, on_delete=models.PROTECT, related_name="deliveries"
    )
    recipient_id = models.BigIntegerField()
    channel = models.CharField(max_length=16)
    batch_key = models.CharField(max_length=128)
    status = models.CharField(max_length=16, default="PENDING")
    attempts = models.PositiveIntegerField(default=0)
    receipt = models.CharField(max_length=255, blank=True)
    error_code = models.CharField(max_length=128, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    claimed_at = models.DateTimeField(null=True)
    sent_at = models.DateTimeField(null=True)
    read_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["operation", "recipient_id", "channel"], name="audit_delivery_once"
            )
        ]
        indexes = [
            models.Index(
                fields=["recipient_id", "channel", "batch_key"], name="audit_delivery_inbox_idx"
            )
        ]

    def __str__(self):
        return f"OperationDelivery:{self.pk}"
