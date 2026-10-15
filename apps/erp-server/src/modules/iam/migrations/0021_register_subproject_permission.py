from django.db import migrations, models


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    ct, _ = (
        apps.get_model("contenttypes", "ContentType")
        .objects.using(alias)
        .get_or_create(app_label="annotation", model="projectinitiationrequest")
    )
    apps.get_model("auth", "Permission").objects.using(alias).get_or_create(
        content_type=ct, codename="create_subproject", defaults={"name": "创建子项目申请"}
    )
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0020_register_output_backfill_permissions"),
        ("annotation", "0057_subproject_drafts"),
    ]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
