"""Durable command receipts and approval-success outbox identities."""

import uuid

from django.db import models


class SubprojectCommand(models.Model):
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    key = models.UUIDField()
    application = models.ForeignKey("annotation.ProjectInitiationRequest", on_delete=models.PROTECT)
    action = models.CharField(max_length=16)
    request_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["actor", "key"], name="subproject_command_actor_key_uq")
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class SubprojectApprovalEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.OneToOneField(
        "annotation.ProjectInitiationRequest", on_delete=models.PROTECT
    )
    project = models.OneToOneField("annotation.Project", on_delete=models.PROTECT)
    quote = models.OneToOneField("annotation.ProjectQuote", on_delete=models.PROTECT, null=True)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    snapshot = models.JSONField()
    group_delivery_attempts = models.PositiveIntegerField(default=0)
    group_delivery_last_at = models.DateTimeField(null=True)
    group_delivered_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"SubprojectApprovalEvent:{self.pk}"
