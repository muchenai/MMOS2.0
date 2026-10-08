"""Frozen definitions only: preserve sources, records, identities, and mode."""

from django.db import migrations, models

PERMISSIONS = (
    ("acceptancebatch", "view_acceptance", "查看验收"),
    ("acceptancebatch", "create_acceptance", "新建验收"),
    ("acceptancebatch", "edit_acceptance", "编辑验收"),
    ("acceptancebatch", "submit_acceptance", "提交验收"),
    ("acceptancebatch", "approve_acceptance", "内部审核通过"),
    ("acceptancebatch", "return_acceptance", "内部审核退回"),
    ("acceptancebatch", "confirm_acceptance", "登记客户通过"),
    ("acceptancebatch", "return_customer_acceptance", "登记客户退回"),
    ("acceptancebatch", "void_acceptance", "作废验收"),
    ("acceptancebatch", "view_acceptance_history", "查看验收历史"),
    ("project", "view_settlement_summary", "查看财务汇总"),
    ("settlementinvoice", "view_settlement_invoice", "查看发票台账"),
    ("settlementreceipt", "view_settlement_receipt", "查看回款台账"),
    ("settlementreceivable", "view_settlement_receivable", "查看应收台账"),
    ("settlementinvoice", "create_settlement_invoice", "登记发票"),
    ("settlementinvoice", "reverse_settlement_invoice", "冲销发票"),
    ("settlementreceipt", "create_settlement_receipt", "登记回款"),
    ("settlementreceipt", "allocate_settlement_receipt", "分配回款"),
    ("settlementreceipt", "reverse_settlement_receipt", "冲销回款"),
    ("receiptallocation", "reverse_settlement_allocation", "冲销回款分配"),
    ("project", "establish_project", "确认立项"),
    ("project", "start_project_execution", "开始执行"),
    ("project", "request_final_acceptance", "发起最终验收"),
    ("project", "reopen_project_execution", "退回执行"),
    ("project", "start_project_settlement", "进入结算"),
    ("project", "close_project", "结项"),
)


def register_permissions(apps, schema_editor):
    alias = schema_editor.connection.alias
    content_types = apps.get_model("contenttypes", "ContentType").objects.using(alias)
    permissions = apps.get_model("auth", "Permission").objects.using(alias)
    for model_name, codename, name in PERMISSIONS:
        model = apps.get_model("annotation", model_name)
        content_type, _ = content_types.get_or_create(
            app_label="annotation", model=model._meta.model_name
        )
        permissions.get_or_create(
            content_type_id=content_type.pk, codename=codename, defaults={"name": name}
        )
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    revision, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=revision.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0010_permission_conversion_state"),
        ("annotation", "0037_granular_acceptance_settlement_permissions"),
    ]

    operations = [
        migrations.RunPython(register_permissions, migrations.RunPython.noop),
    ]
