"""仅增加模型状态；业务表已由 annotation 历史迁移建立。"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0006_integrationinboxevent_event_id_and_more"),
        ("audit", "0002_auditevent_target_user_alter_auditevent_actor"),
    ]
    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.CreateModel(
                    name="AuditLog",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "audit_log"},
                ),
                migrations.CreateModel(
                    name="SensitiveAccessLog",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "sensitive_access_log"},
                ),
                migrations.CreateModel(
                    name="ExportLog",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "export_log"},
                ),
            ],
        ),
    ]
