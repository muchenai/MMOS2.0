import django.db.models.deletion
from django.db import migrations, models


def promote_positions_to_company(apps, schema_editor):
    organization = apps.get_model("organization", "Organization")
    position = apps.get_model("organization", "Position")
    for item in position.objects.using(schema_editor.connection.alias).all().iterator():
        current = organization.objects.using(schema_editor.connection.alias).get(
            pk=item.organization_id
        )
        seen = set()
        while current.organization_type != "COMPANY":
            if current.pk in seen or current.parent_id is None:
                raise RuntimeError(
                    "Existing position has no company ancestor; map the organization before upgrading"
                )
            seen.add(current.pk)
            current = organization.objects.using(schema_editor.connection.alias).get(
                pk=current.parent_id
            )
        if item.organization_id != current.pk:
            item.legacy_organization_id = item.organization_id
            item.organization_id = current.pk
            item.save(update_fields=["legacy_organization", "organization"])


def restore_position_organization(apps, schema_editor):
    position = apps.get_model("organization", "Position")
    for item in position.objects.using(schema_editor.connection.alias).exclude(
        legacy_organization_id__isnull=True
    ):
        item.organization_id = item.legacy_organization_id
        item.save(update_fields=["organization"])


class Migration(migrations.Migration):
    dependencies = [("organization", "0001_initial")]

    operations = [
        migrations.AlterModelOptions(
            name="organization",
            options={
                "db_table": "organization",
                "permissions": [("manage_organization", "维护组织与职位")],
            },
        ),
        migrations.AddField(
            model_name="position",
            name="legacy_organization",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="legacy_positions",
                to="organization.organization",
            ),
        ),
        migrations.RunPython(promote_positions_to_company, restore_position_organization),
    ]
