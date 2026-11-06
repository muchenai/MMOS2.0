"""Register independently assignable operations; grants require explicit conversion."""

from django.db import migrations, models

DEFINITIONS = (
    ("annotation", "customer", "view_customers", "查看客户完整资料"),
    ("annotation", "customer", "create_customer", "新增客户"),
    ("annotation", "customer", "edit_customer", "编辑客户资料"),
    ("annotation", "customer", "set_customer_status", "启停客户"),
    ("annotation", "customer", "delete_customer", "删除客户"),
    ("annotation", "operatingweeklyreport", "manage_operating_external_rates", "维护外部人员费率"),
    ("annotation", "operatingweeklyreport", "manage_operating_month_days", "维护项目计费天数"),
    ("organization", "organization", "manage_operating_calendar", "维护公司工作日历"),
    ("annotation", "operatingweeklyreport", "create_cash_entry", "登记日记账流水"),
    ("annotation", "operatingweeklyreport", "allocate_cash_entry", "分配日记账业务关联"),
    ("annotation", "projectquote", "perform_project_quotation", "执行项目报价"),
    ("annotation", "externalworksubject", "view_external_people", "查看外部人员档案"),
    ("annotation", "externalworksubject", "verify_external_person", "核实外部人员身份"),
    ("annotation", "externalworksubject", "merge_external_people", "合并外部人员档案"),
    ("annotation", "externalworksubject", "split_external_person", "拆分外部人员档案"),
)


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    Permission = apps.get_model("auth", "Permission")
    ContentType = apps.get_model("contenttypes", "ContentType")
    for app, model, code, name in DEFINITIONS:
        ct, _ = ContentType.objects.using(alias).get_or_create(app_label=app, model=model)
        Permission.objects.using(alias).get_or_create(
            content_type=ct, codename=code, defaults={"name": name}
        )
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    row, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=row.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0028_project_incentive_permissions"),
        ("annotation", "0114_external_people_permissions"),
        ("organization", "0010_permission_refinements"),
    ]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
