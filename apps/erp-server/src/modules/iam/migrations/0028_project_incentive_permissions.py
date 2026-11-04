"""Register independent incentive permissions, without expanding any existing grants."""

from django.db import migrations, models


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    permission = apps.get_model("auth", "Permission")
    content_type = apps.get_model("contenttypes", "ContentType")
    for app_label, model, definitions in (
        (
            "annotation",
            "projectincentiveplan",
            (
                ("view_project_incentive_plans", "查看项目专项激励方案"),
                ("view_project_incentive_sensitive_attachments", "查看专项激励敏感附件"),
                ("link_project_incentive_plans", "关联项目专项激励方案"),
            ),
        ),
        (
            "integration",
            "projectincentivesource",
            (
                ("manage_project_incentive_sync", "配置项目专项激励同步"),
                ("retry_project_incentive_sync", "重试项目专项激励同步"),
            ),
        ),
    ):
        ct, _ = content_type.objects.using(alias).get_or_create(app_label=app_label, model=model)
        for codename, name in definitions:
            permission.objects.using(alias).get_or_create(
                content_type=ct, codename=codename, defaults={"name": name}
            )
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0027_merge_finance_project_signing"),
        ("annotation", "0107_project_incentives"),
        ("integration", "0035_project_incentives"),
    ]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
