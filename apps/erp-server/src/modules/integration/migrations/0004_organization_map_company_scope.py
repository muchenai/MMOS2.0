from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("integration", "0003_organization_sync")]

    operations = [
        migrations.RemoveConstraint(
            model_name="organizationexternalmap", name="org_map_external_uq"
        ),
        migrations.AddField(
            model_name="organizationexternalmap",
            name="company_id",
            field=models.BigIntegerField(default=0),
        ),
        migrations.AddConstraint(
            model_name="organizationexternalmap",
            constraint=models.UniqueConstraint(
                fields=("app_id", "tenant_key", "kind", "company_id", "external_id"),
                name="org_map_external_uq",
            ),
        ),
    ]
