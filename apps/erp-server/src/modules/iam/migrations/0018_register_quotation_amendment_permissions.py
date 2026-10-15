"""Register exact amendment operations without granting any existing role."""

from django.db import migrations, models


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    content_type, _ = (
        apps.get_model("contenttypes", "ContentType")
        .objects.using(alias)
        .get_or_create(app_label="annotation", model="projectquote")
    )
    permissions = apps.get_model("auth", "Permission").objects.using(alias)
    for code, name in (
        ("request_quotation_amendment", "申请修改报价"),
        ("review_quotation_amendment", "审核报价修改"),
        ("apply_quotation_amendment", "直接修改报价"),
        ("adjust_quotation_history", "调整报价历史金额"),
        ("resolve_quotation_adjustment", "登记报价差额处理"),
    ):
        permissions.get_or_create(content_type=content_type, codename=code, defaults={"name": name})
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0017_directory_account_confirmation"),
        ("annotation", "0050_quotation_amendments"),
    ]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
