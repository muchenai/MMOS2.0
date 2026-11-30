from django.db import models


class DecemberCostImportBatch(models.Model):
    """Frozen projected rows and their diagnostics, retained for reconciliation and replay."""

    source = models.CharField(max_length=8)
    source_identity = models.JSONField(default=dict)
    captured_at = models.DateTimeField()
    snapshot = models.JSONField(default=list)
    state = models.CharField(max_length=16)
    issues = models.JSONField(default=list)
    applied_at = models.DateTimeField(null=True)
    applied_count = models.PositiveIntegerField(default=0)

    class Meta:
        default_permissions = ()
        indexes = [models.Index(fields=["source", "-captured_at"], name="cost_import_snapshot_idx")]

    def __str__(self):
        return f"DecemberCostImportBatch:{self.pk}"
