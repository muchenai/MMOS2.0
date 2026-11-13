"""Durable synchronous command receipts. Successful keys are retained."""

import uuid

from django.conf import settings
from django.db import models


class CommandExecution(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    grant_id = models.UUIDField()
    command_id = models.CharField(max_length=100)
    operation_revision = models.CharField(max_length=32)
    idempotency_key = models.CharField(max_length=128)
    digest = models.CharField(max_length=64)
    result_reference = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "command_id", "idempotency_key"],
                name="command_execution_key_uq",
            )
        ]

    def __str__(self):
        return f"CommandExecution:{self.pk}"
