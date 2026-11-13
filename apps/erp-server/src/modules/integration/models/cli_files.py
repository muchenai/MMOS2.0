"""Permanent CLI upload receipts and explicitly confirmed cleanup state."""

from django.db import models


class CliFileUpload(models.Model):
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=128)
    digest = models.CharField(max_length=64)
    grant_id = models.UUIDField(null=True)
    request_id = models.CharField(max_length=128, blank=True)
    file_object = models.OneToOneField("integration.FileObject", on_delete=models.PROTECT)
    status = models.CharField(max_length=32, default="UPLOADING")
    ready_at = models.DateTimeField(null=True)
    confirmed_at = models.DateTimeField(null=True)
    attempts = models.PositiveIntegerField(default=0)
    lease_until = models.DateTimeField(null=True)
    claim = models.CharField(max_length=32, blank=True)
    error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="cli_file_actor_key_unique"
            )
        ]

    def __str__(self):
        return f"CliFileUpload:{self.pk}"
