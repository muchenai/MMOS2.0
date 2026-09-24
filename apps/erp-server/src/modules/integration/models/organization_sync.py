"""组织目录的飞书外部映射与可恢复同步批次。"""

from django.db import models


class OrganizationExternalMap(models.Model):
    id = models.BigAutoField(primary_key=True)
    app_id = models.CharField(max_length=64)
    tenant_key = models.CharField(max_length=128)
    kind = models.CharField(max_length=32)
    company_id = models.BigIntegerField(default=0)
    external_id = models.CharField(max_length=128)
    internal_id = models.BigIntegerField()
    external_name = models.CharField(max_length=255, blank=True)
    last_pushed = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "organization_external_map"
        constraints = [
            models.UniqueConstraint(
                fields=["app_id", "tenant_key", "kind", "company_id", "external_id"],
                name="org_map_external_uq",
            ),
            models.UniqueConstraint(
                fields=["app_id", "tenant_key", "kind", "internal_id"],
                name="org_map_internal_uq",
            ),
        ]

    def __str__(self):
        return f"{self.kind}:{self.internal_id}→{self.external_id}"


class OrganizationSyncBatch(models.Model):
    id = models.BigAutoField(primary_key=True)
    app_id = models.CharField(max_length=64)
    tenant_key = models.CharField(max_length=128)
    direction = models.CharField(max_length=16)
    status = models.CharField(max_length=32)
    actor_id = models.BigIntegerField(null=True, blank=True)
    preview_version = models.CharField(max_length=64, blank=True)
    snapshot_hash = models.CharField(max_length=64, blank=True)
    snapshot = models.JSONField(default=dict, blank=True)
    company_roots = models.JSONField(default=dict, blank=True)
    counts = models.JSONField(default=dict, blank=True)
    conflicts = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "organization_sync_batch"
        indexes = [
            models.Index(fields=["direction", "status", "created_at"], name="org_batch_state_idx")
        ]

    def __str__(self):
        return f"OrganizationSyncBatch:{self.pk}"


class OrganizationSyncConfig(models.Model):
    id = models.BigAutoField(primary_key=True)
    app_id = models.CharField(max_length=64)
    tenant_key = models.CharField(max_length=128)
    mode = models.CharField(max_length=16, default="INITIALIZING")
    company_roots = models.JSONField(default=dict, blank=True)
    cutover_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "organization_sync_config"
        constraints = [
            models.UniqueConstraint(fields=["app_id", "tenant_key"], name="org_sync_config_uq")
        ]

    def __str__(self):
        return f"OrganizationSyncConfig:{self.app_id}:{self.tenant_key}"


class OrganizationSyncItem(models.Model):
    id = models.BigAutoField(primary_key=True)
    batch = models.ForeignKey(OrganizationSyncBatch, on_delete=models.CASCADE, related_name="items")
    kind = models.CharField(max_length=32)
    internal_id = models.BigIntegerField(null=True, blank=True)
    external_id = models.CharField(max_length=128, blank=True)
    status = models.CharField(max_length=32)
    before = models.JSONField(default=dict, blank=True)
    after = models.JSONField(default=dict, blank=True)
    attempt_count = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "organization_sync_item"
        constraints = [
            models.UniqueConstraint(
                fields=["batch", "kind", "internal_id"],
                condition=models.Q(internal_id__isnull=False),
                name="org_item_internal_uq",
            ),
            models.UniqueConstraint(
                fields=["batch", "kind", "external_id"],
                condition=~models.Q(external_id=""),
                name="org_item_external_uq",
            ),
        ]

    def __str__(self):
        return f"OrganizationSyncItem:{self.pk}"
