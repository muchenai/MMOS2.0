"""登记按员工授权的实薪与收款资料权限。"""

from django.db import migrations, models

NEW_PERMISSIONS = [
    ("view_person_salary", "查看员工实薪"),
    ("record_renewal_salary", "登记续签实薪"),
    ("view_person_bank_summary", "查看员工收款资料摘要"),
    ("view_person_bank_details", "查看员工收款资料明细"),
]


def register(apps, schema_editor):
    alias = schema_editor.connection.alias
    content_types = apps.get_model("contenttypes", "ContentType").objects.using(alias)
    permissions = apps.get_model("auth", "Permission").objects.using(alias)
    person_type, _ = content_types.get_or_create(app_label="hr", model="person")
    for codename, name in NEW_PERMISSIONS:
        permissions.get_or_create(
            content_type=person_type, codename=codename, defaults={"name": name}
        )
    revisions = apps.get_model("iam", "AuthorizationRevision").objects.using(alias)
    revision, _ = revisions.get_or_create(pk=1)
    revisions.filter(pk=revision.pk).update(version=models.F("version") + 1)


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0075_recruitment_291_flow"),
        ("iam", "0046_project_cost_detail_permission"),
    ]
    operations = [
        migrations.AlterModelOptions(
            name="person",
            options={
                "permissions": [
                    ("manage_people", "维护最小人员资料"),
                    ("view_people", "查看人员"),
                    ("create_person", "新增人员"),
                    ("edit_person", "编辑人员资料"),
                    ("set_person_status", "启停人员"),
                    ("view_person_sensitive_profile", "查看人员证件资料"),
                    ("view_person_material_attachments", "查看人员资料附件"),
                    ("sync_person_attendance", "人事同步及重读人员飞书考勤"),
                    ("view_people_dashboard", "查看人事看板"),
                    *NEW_PERMISSIONS,
                ],
            },
        ),
        migrations.RunPython(register, migrations.RunPython.noop),
    ]
