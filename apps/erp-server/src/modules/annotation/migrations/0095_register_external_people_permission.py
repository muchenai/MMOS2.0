"""Register independent maintenance authority; never grant it to existing identities."""

from django.db import migrations, models


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    content_type, _ = (
        apps.get_model("contenttypes", "ContentType")
        .objects.using(alias)
        .get_or_create(app_label="annotation", model="externalworksubject")
    )
    apps.get_model("auth", "Permission").objects.using(alias).get_or_create(
        content_type=content_type,
        codename="manage_external_people",
        defaults={"name": "维护外部产出人员"},
    )
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0094_external_output_identity"),
        ("iam", "0027_merge_finance_project_signing"),
    ]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
