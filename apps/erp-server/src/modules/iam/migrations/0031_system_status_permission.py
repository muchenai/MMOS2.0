"""Register the explicit runtime observation permission without granting it."""

from django.db import migrations, models


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    content_type, _ = (
        apps.get_model("contenttypes", "ContentType")
        .objects.using(alias)
        .get_or_create(app_label="iam", model="roleprofile")
    )
    apps.get_model("auth", "Permission").objects.using(alias).get_or_create(
        content_type=content_type,
        codename="view_system_status",
        defaults={"name": "查看系统运行状态"},
    )
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [("iam", "0030_operating_amount_permissions")]
    operations = [
        migrations.AlterModelOptions(
            name="roleprofile",
            options={
                "permissions": [
                    ("view_permission_management", "查看权限配置及历史授权"),
                    ("view_system_status", "查看系统运行状态"),
                ]
            },
        ),
        migrations.RunPython(register, migrations.RunPython.noop),
    ]
