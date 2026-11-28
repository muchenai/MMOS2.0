from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0058_people_dashboard_permission"),
        ("hr", "0061_renewal_discovery_key"),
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
                ],
            },
        ),
    ]
