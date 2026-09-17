"""仅增加模型状态；业务表已由 annotation 历史迁移建立。"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0006_integrationinboxevent_event_id_and_more"),
    ]
    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.CreateModel(
                    name="FileObject",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "file_object"},
                ),
                migrations.CreateModel(
                    name="BusinessAttachment",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "business_attachment"},
                ),
                migrations.CreateModel(
                    name="FeishuTenant",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "feishu_tenant"},
                ),
                migrations.CreateModel(
                    name="IntegrationInboxEvent",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "event_id": models.CharField(
                                blank=True, max_length=256, null=True, unique=True
                            ),
                            "event_type": models.CharField(blank=True, max_length=128),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "integration_inbox_event"},
                ),
                migrations.CreateModel(
                    name="IntegrationSyncBatch",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "integration_sync_batch"},
                ),
                migrations.CreateModel(
                    name="IntegrationSyncFailure",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "integration_sync_failure"},
                ),
            ],
        ),
    ]
