"""独立同步动作仅注册，不给角色、人员或系统主体自动授权。"""

from django.db import migrations, models


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    content_types = apps.get_model("contenttypes", "ContentType").objects.using(alias)
    permissions = apps.get_model("auth", "Permission").objects.using(alias)
    integration_type, _ = content_types.get_or_create(
        app_label="integration", model="integrationsyncbatch"
    )
    iam_type, _ = content_types.get_or_create(app_label="iam", model="user")
    for codename, name in (
        ("view_sync", "查看同步批次"),
        ("preview_sync", "生成同步预览"),
        ("confirm_import", "确认人员组织导入"),
        ("manage_mapping", "维护飞书映射"),
        ("confirm_writeback", "确认飞书回写"),
        ("retry_sync", "重试同步明细"),
        ("view_approval_events", "查看人事审批事件"),
    ):
        permissions.get_or_create(
            content_type=integration_type, codename=codename, defaults={"name": name}
        )
    permissions.get_or_create(
        content_type=iam_type,
        codename="provision_directory_accounts",
        defaults={"name": "开通通讯录人员登录"},
    )
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0015_integration_authority_foundation"),
        ("integration", "0004_fileobject_checksum_fileobject_content_type_and_more"),
    ]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
