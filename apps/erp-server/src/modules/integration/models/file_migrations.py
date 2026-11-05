"""Operator-owned inventories and fenced per-object copy receipts."""

from uuid import uuid4

from django.conf import settings
from django.db import models


class FileMigrationBatch(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    source_profile = models.CharField(max_length=64)
    target_location = models.JSONField()
    state = models.CharField(max_length=16, default="INVENTORYING")
    error_code = models.CharField(max_length=64, blank=True)
    counts = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()

    def __str__(self):
        return f"FileMigrationBatch:{self.pk}"


class FileMigrationItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    batch = models.ForeignKey(FileMigrationBatch, on_delete=models.PROTECT, related_name="items")
    identity = models.CharField(max_length=64)
    kind = models.CharField(max_length=24)
    file_object = models.ForeignKey("integration.FileObject", null=True, on_delete=models.PROTECT)
    incentive_attachment = models.ForeignKey(
        "integration.ProjectIncentiveAttachment", null=True, on_delete=models.PROTECT
    )
    source_path = models.TextField()
    expected_size = models.PositiveBigIntegerField(null=True)
    expected_checksum = models.CharField(max_length=64, blank=True)
    target_key = models.TextField(blank=True)
    source_snapshot = models.JSONField(default=dict)
    state = models.CharField(max_length=16, default="PENDING")
    error_code = models.CharField(max_length=64, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    lease_token = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["batch", "identity"], name="file_migration_item_uq"),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        kind="FILE_OBJECT",
                        file_object__isnull=False,
                        incentive_attachment__isnull=True,
                    )
                    | models.Q(
                        kind="INCENTIVE_ATTACHMENT",
                        file_object__isnull=True,
                        incentive_attachment__isnull=False,
                    )
                    | models.Q(
                        kind="UNREGISTERED",
                        file_object__isnull=True,
                        incentive_attachment__isnull=True,
                    )
                ),
                name="file_migration_item_owner_ck",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(lease_token__isnull=True, lease_until__isnull=True)
                    | models.Q(lease_token__isnull=False, lease_until__isnull=False)
                ),
                name="file_migration_item_lease_ck",
            ),
        ]

    def __str__(self):
        return f"FileMigrationItem:{self.pk}"
