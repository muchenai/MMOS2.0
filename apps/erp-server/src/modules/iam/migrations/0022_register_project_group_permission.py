"""Register the manual-only operation; never derive or create grants."""

from django.db import migrations, models


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    content_type, _ = (
        apps.get_model("contenttypes", "ContentType")
        .objects.using(alias)
        .get_or_create(app_label="integration", model="projectgroupconfiguration")
    )
    apps.get_model("auth", "Permission").objects.using(alias).get_or_create(
        content_type=content_type,
        codename="configure_project_groups",
        defaults={"name": "配置项目飞书群"},
    )
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0021_register_subproject_permission"),
        ("integration", "0020_projectgroupconfiguration_and_more"),
    ]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
