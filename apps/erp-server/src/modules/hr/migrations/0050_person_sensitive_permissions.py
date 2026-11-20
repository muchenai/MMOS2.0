from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("hr", "0049_training_account_exit")]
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
                ],
            },
        ),
    ]
