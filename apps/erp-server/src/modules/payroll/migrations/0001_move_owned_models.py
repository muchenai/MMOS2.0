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
                    name="SalaryProfile",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "salary_profile"},
                ),
                migrations.CreateModel(
                    name="PayrollBatch",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "payroll_batch"},
                ),
                migrations.CreateModel(
                    name="PayrollResult",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "payroll_result"},
                ),
                migrations.CreateModel(
                    name="PayrollResultItem",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "payroll_result_item"},
                ),
                migrations.CreateModel(
                    name="PayrollStatement",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "payroll_statement"},
                ),
                migrations.CreateModel(
                    name="PositionCost",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "position_cost"},
                ),
                migrations.CreateModel(
                    name="PositionCostHistory",
                    fields=list(
                        {
                            "created_at": models.DateTimeField(auto_now_add=True),
                            "details": models.JSONField(blank=True, default=dict),
                            "id": models.BigAutoField(primary_key=True, serialize=False),
                            "status": models.CharField(default="ACTIVE", max_length=32),
                            "updated_at": models.DateTimeField(auto_now=True),
                        }.items()
                    ),
                    options={"db_table": "position_cost_history"},
                ),
            ],
        ),
    ]
