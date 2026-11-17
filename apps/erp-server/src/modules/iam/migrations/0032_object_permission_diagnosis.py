"""Register a superuser-only diagnostic capability without granting any role."""

from django.db import migrations


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    content_type, _ = (
        apps.get_model("contenttypes", "ContentType")
        .objects.using(alias)
        .get_or_create(app_label="iam", model="roleprofile")
    )
    apps.get_model("auth", "Permission").objects.using(alias).get_or_create(
        content_type=content_type,
        codename="diagnose_object_permissions",
        defaults={"name": "诊断对象操作权限（仅超级管理员）"},
    )


class Migration(migrations.Migration):
    dependencies = [("iam", "0031_system_status_permission")]
    operations = [
        migrations.AlterModelOptions(
            name="roleprofile",
            options={
                "permissions": [
                    ("view_permission_management", "查看权限配置及历史授权"),
                    ("view_system_status", "查看系统运行状态"),
                    ("diagnose_object_permissions", "诊断对象操作权限（仅超级管理员）"),
                ]
            },
        ),
        migrations.RunPython(register, migrations.RunPython.noop),
    ]
