import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("integration", "0002_trial_resource_inbox")]

    operations = [
        migrations.CreateModel(
            name="OrganizationExternalMap",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("app_id", models.CharField(max_length=64)),
                ("tenant_key", models.CharField(max_length=128)),
                ("kind", models.CharField(max_length=32)),
                ("external_id", models.CharField(max_length=128)),
                ("internal_id", models.BigIntegerField()),
                ("external_name", models.CharField(blank=True, max_length=255)),
                ("last_pushed", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "db_table": "organization_external_map",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("app_id", "tenant_key", "kind", "external_id"),
                        name="org_map_external_uq",
                    ),
                    models.UniqueConstraint(
                        fields=("app_id", "tenant_key", "kind", "internal_id"),
                        name="org_map_internal_uq",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="OrganizationSyncBatch",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("app_id", models.CharField(max_length=64)),
                ("tenant_key", models.CharField(max_length=128)),
                ("direction", models.CharField(max_length=16)),
                ("status", models.CharField(max_length=32)),
                ("actor_id", models.BigIntegerField(blank=True, null=True)),
                ("preview_version", models.CharField(blank=True, max_length=64)),
                ("snapshot_hash", models.CharField(blank=True, max_length=64)),
                ("snapshot", models.JSONField(blank=True, default=dict)),
                ("company_roots", models.JSONField(blank=True, default=dict)),
                ("counts", models.JSONField(blank=True, default=dict)),
                ("conflicts", models.JSONField(blank=True, default=list)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "db_table": "organization_sync_batch",
                "indexes": [
                    models.Index(
                        fields=["direction", "status", "created_at"],
                        name="org_batch_state_idx",
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="OrganizationSyncItem",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("kind", models.CharField(max_length=32)),
                ("internal_id", models.BigIntegerField(blank=True, null=True)),
                ("external_id", models.CharField(blank=True, max_length=128)),
                ("status", models.CharField(max_length=32)),
                ("before", models.JSONField(blank=True, default=dict)),
                ("after", models.JSONField(blank=True, default=dict)),
                ("attempt_count", models.PositiveIntegerField(default=0)),
                ("error_code", models.CharField(blank=True, max_length=64)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "batch",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="items",
                        to="integration.organizationsyncbatch",
                    ),
                ),
            ],
            options={
                "db_table": "organization_sync_item",
                "constraints": [
                    models.UniqueConstraint(
                        condition=models.Q(internal_id__isnull=False),
                        fields=("batch", "kind", "internal_id"),
                        name="org_item_internal_uq",
                    ),
                    models.UniqueConstraint(
                        condition=~models.Q(external_id=""),
                        fields=("batch", "kind", "external_id"),
                        name="org_item_external_uq",
                    ),
                ],
            },
        ),
    ]
