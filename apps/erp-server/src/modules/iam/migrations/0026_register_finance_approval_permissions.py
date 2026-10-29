"""Register finance capabilities without granting them to any user or role."""

from django.db import migrations, models


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    content_type, _ = (
        apps.get_model("contenttypes", "ContentType")
        .objects.using(alias)
        .get_or_create(app_label="integration", model="financeapprovalrecord")
    )
    permissions = apps.get_model("auth", "Permission").objects.using(alias)
    for codename, name in (
        ("view_finance_approval", "查看财务审批记录"),
        ("read_finance_approval", "读取财务审批"),
    ):
        permissions.get_or_create(
            content_type=content_type, codename=codename, defaults={"name": name}
        )
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0025_application_assigned_scope"),
        ("integration", "0029_finance_approval_reads"),
    ]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
