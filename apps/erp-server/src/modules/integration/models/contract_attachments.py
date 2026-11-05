"""Durable archive and exact private upload reservation for each source attachment."""

from django.db import models


class ContractAttachment(models.Model):
    source = models.ForeignKey("integration.ContractSource", on_delete=models.PROTECT)
    source_record_id = models.CharField(max_length=256)
    field_id = models.CharField(max_length=256)
    field = models.CharField(max_length=64)
    file_token = models.CharField(max_length=256)
    name = models.CharField(max_length=255)
    expected_size = models.PositiveBigIntegerField(null=True)
    size = models.PositiveBigIntegerField(null=True)
    content_type = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=16, default="PENDING")
    error_code = models.CharField(max_length=64, blank=True)
    current = models.BooleanField(default=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    lease_token = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    storage_key = models.CharField(max_length=1000, blank=True)
    storage_backend = models.CharField(max_length=16, blank=True)
    storage_location = models.JSONField(default=dict)
    checksum = models.CharField(max_length=64, blank=True)
    preview_safe = models.BooleanField(default=False)
    source_identity = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["source", "source_record_id", "field_id", "file_token"],
                name="contract_attachment_identity_uq",
            )
        ]

    def __str__(self):
        return f"ContractAttachment:{self.pk}"
