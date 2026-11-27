import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0057_explicit_training_outcome"),
        ("integration", "0050_remove_integrationinboxevent_inbox_observation_transport_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="FeishuPersonnelSourceSnapshot",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                (
                    "source",
                    models.CharField(default="FEISHU_PERSONNEL_MASTER", max_length=64),
                ),
                ("employee_no_snapshot", models.CharField(max_length=64)),
                ("source_record_id", models.CharField(blank=True, default="", max_length=128)),
                ("snapshot", models.JSONField(blank=True, default=dict)),
                ("mapped_field_count", models.PositiveSmallIntegerField(default=0)),
                ("mapping_digest", models.CharField(blank=True, default="", max_length=64)),
                (
                    "state",
                    models.CharField(
                        choices=[("AVAILABLE", "已读取"), ("FAILED", "读取失败")],
                        default="FAILED",
                        max_length=16,
                    ),
                ),
                ("last_attempt_at", models.DateTimeField(blank=True, null=True)),
                ("last_success_at", models.DateTimeField(blank=True, null=True)),
                ("failure_reason", models.CharField(blank=True, default="", max_length=128)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "person",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="feishu_personnel_source_snapshots",
                        to="hr.person",
                    ),
                ),
            ],
            options={
                "db_table": "feishu_personnel_source_snapshot",
                "default_permissions": (),
                "indexes": [
                    models.Index(
                        fields=["source", "employee_no_snapshot"],
                        name="fsp_source_emp_idx",
                    ),
                    models.Index(
                        fields=["state", "last_attempt_at"],
                        name="fsp_source_state_idx",
                    ),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("person", "source"), name="feishu_personnel_source_person_uq"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(employee_no_snapshot__regex=r"^\S+$"),
                        name="feishu_personnel_source_employee_no_valid",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(mapped_field_count__gte=0),
                        name="feishu_personnel_source_field_count_valid",
                    ),
                ],
            },
        ),
    ]
