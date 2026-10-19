"""Register independent PMO assignment authority without deriving existing grants."""

from django.db import migrations, models


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    ct, _ = (
        apps.get_model("contenttypes", "ContentType")
        .objects.using(alias)
        .get_or_create(app_label="annotation", model="projectinitiationrequest")
    )
    apps.get_model("auth", "Permission").objects.using(alias).get_or_create(
        content_type=ct,
        codename="assign_application_pm",
        defaults={"name": "PMO发起立项并指定PM"},
    )
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0023_merge_quotation_amendments_and_project_groups"),
        ("annotation", "0064_pmo_initiation_permission"),
    ]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
