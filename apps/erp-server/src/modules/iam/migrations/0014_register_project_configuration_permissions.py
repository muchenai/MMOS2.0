"""Independent output maintenance and notification visibility; no role grants."""

from django.db import migrations, models


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    content_type, _ = (
        apps.get_model("contenttypes", "ContentType")
        .objects.using(alias)
        .get_or_create(app_label="annotation", model="project")
    )
    permissions = apps.get_model("auth", "Permission").objects.using(alias)
    for code, name in (
        ("manage_project_output_configuration", "维护产出配置"),
        ("view_project_notifications", "查看项目通知"),
    ):
        permissions.get_or_create(content_type=content_type, codename=code, defaults={"name": name})
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [("iam", "0013_register_execution_permissions")]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
