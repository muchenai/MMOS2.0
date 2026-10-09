"""Register independent execution rights without granting or switching modes."""

from django.db import migrations, models

PERMISSIONS = (
    ("project", "request_execution_recruitment", "申请执行招聘"),
    ("project", "retry_execution_recruitment", "重试执行招聘"),
    ("project", "pause_project_execution", "暂停执行"),
    ("project", "resume_project_execution", "恢复执行"),
    ("project", "update_project_execution_plan", "更新执行计划"),
    ("acceptancebatch", "withdraw_acceptance", "撤回验收"),
    ("acceptancebatch", "retry_acceptance_billing", "重试验收财务交接"),
)


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    types = apps.get_model("contenttypes", "ContentType").objects.using(alias)
    permissions = apps.get_model("auth", "Permission").objects.using(alias)
    for model, code, name in PERMISSIONS:
        content_type, _ = types.get_or_create(app_label="annotation", model=model)
        permissions.get_or_create(content_type=content_type, codename=code, defaults={"name": name})
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0012_merge_permission_runtime"),
        ("annotation", "0044_merge_permission_runtime"),
    ]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
