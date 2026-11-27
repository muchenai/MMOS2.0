import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0057_explicit_training_outcome"),
        ("integration", "0051_feishu_personnel_source_snapshot"),
    ]

    operations = [
        migrations.CreateModel(
            name="FeishuPersonalAttendanceRead",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("month", models.DateField()),
                ("source_user_id", models.CharField(blank=True, default="", max_length=128)),
                (
                    "source_employee_type",
                    models.CharField(default="employee_id", max_length=32),
                ),
                (
                    "read_mode",
                    models.CharField(
                        choices=[
                            ("MANUAL", "人工读取"),
                            ("PREVIOUS_MONTH", "上月批量读取"),
                            ("REREAD", "历史重读"),
                        ],
                        default="MANUAL",
                        max_length=24,
                    ),
                ),
                (
                    "state",
                    models.CharField(
                        choices=[("SUCCESS", "读取成功"), ("FAILED", "读取失败")],
                        max_length=16,
                    ),
                ),
                ("daily", models.JSONField(blank=True, default=list)),
                ("total_hours", models.CharField(blank=True, default="", max_length=32)),
                ("total_days", models.CharField(blank=True, default="", max_length=32)),
                ("source_snapshot", models.JSONField(blank=True, default=dict)),
                ("mapping", models.JSONField(blank=True, default=dict)),
                ("failure_reason", models.CharField(blank=True, default="", max_length=128)),
                ("attempted_at", models.DateTimeField()),
                ("read_at", models.DateTimeField(blank=True, null=True)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "person",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="feishu_personal_attendance_reads",
                        to="hr.person",
                    ),
                ),
            ],
            options={
                "db_table": "feishu_personal_attendance_read",
                "default_permissions": (),
                "indexes": [
                    models.Index(
                        fields=["person", "month", "-attempted_at"],
                        name="fsp_att_person_month_idx",
                    ),
                    models.Index(
                        fields=["state", "attempted_at"], name="fsp_att_state_attempt_idx"
                    ),
                ],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(month__day=1),
                        name="feishu_personal_attendance_month_first",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(version__gte=1),
                        name="feishu_personal_attendance_version_valid",
                    ),
                ],
            },
        ),
    ]
