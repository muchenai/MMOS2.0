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
    # NULL 表示已绑定请求摘要，尚无可重放的成功结果。已有回执保留原值。
    result_reference = models.JSONField(default=dict, null=True)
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


class CommandPlan(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    grant_id = models.UUIDField()
    command_id = models.CharField(max_length=100)
    operation_revision = models.CharField(max_length=32)
    canonical_params = models.JSONField()
    params_digest = models.CharField(max_length=64)
    bindings = models.JSONField()
    bindings_digest = models.CharField(max_length=64)
    impact = models.JSONField()
    expires_at = models.DateTimeField()
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.PROTECT,
        related_name="confirmed_cli_plans",
    )
    confirmed_at = models.DateTimeField(null=True)
    confirmed_via_grant = models.BooleanField(default=False)
    consumed_by_execution = models.OneToOneField(
        CommandExecution, null=True, on_delete=models.PROTECT
    )
    consumed_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"CommandPlan:{self.pk}"
