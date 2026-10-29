"""Durable result for an actor's idempotent historical project import."""

from django.db import models


class HistoricalProjectImportBatch(models.Model):
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=128)
    fingerprint = models.CharField(max_length=64)
    result = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "annotation_historical_project_import_batch"
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="historical_import_actor_key_uq"
            )
        ]

    def __str__(self):
        return f"HistoricalProjectImportBatch:{self.pk}"
