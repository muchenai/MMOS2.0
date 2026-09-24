from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("integration", "0004_organization_map_company_scope")]

    operations = [
        migrations.CreateModel(
            name="OrganizationSyncConfig",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("app_id", models.CharField(max_length=64)),
                ("tenant_key", models.CharField(max_length=128)),
                ("mode", models.CharField(default="INITIALIZING", max_length=16)),
                ("company_roots", models.JSONField(blank=True, default=dict)),
                ("cutover_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "db_table": "organization_sync_config",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("app_id", "tenant_key"), name="org_sync_config_uq"
                    )
                ],
            },
        ),
    ]
