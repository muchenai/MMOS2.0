"""仅增加模型状态；业务表已由 annotation 历史迁移建立。"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0006_integrationinboxevent_event_id_and_more"),
        ("iam", "0002_oauthattempt_user_auth_version_feishuidentity_and_more"),
    ]
    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.CreateModel(
                    name="DataScopeRule",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "data_scope_rule"},
                ),
                migrations.CreateModel(
                    name="LegacyFeishuIdentity",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "feishu_identity"},
                ),
            ],
        ),
    ]
