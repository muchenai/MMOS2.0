from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("organization", "0004_company_position_expand")]

    operations = [
        migrations.AlterModelOptions(
            name="organization",
            options={
                "permissions": [
                    ("manage_structure", "维护组织和职位结构"),
                    ("view_companies", "查看公司"),
                    ("create_company", "初始化公司"),
                    ("edit_company", "编辑公司资料"),
                    ("set_company_status", "启停公司"),
                    ("view_departments", "查看部门"),
                    ("create_department", "新增部门"),
                    ("edit_department", "编辑部门资料"),
                    ("reparent_department", "调整部门层级"),
                    ("set_department_status", "启停部门"),
                ]
            },
        ),
    ]
