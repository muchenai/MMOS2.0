import django.db.models.deletion
from django.db import migrations, models

PROJECT_STATUS_CHOICES = [
    ("WAITING_TRIAL", "待试标"),
    ("TRIAL", "试标中"),
    ("TRIAL_SUCCEEDED", "试标成功"),
    ("RETROSPECTIVE", "复盘中"),
    ("TRIAL_FAILED", "试标失败"),
    ("QUOTING", "报价中"),
    ("ESTABLISHED", "已立项"),
    ("OPERATING", "执行中"),
    ("ACCEPTING", "验收中"),
    ("SETTLING", "结算中"),
    ("CLOSED", "已结项"),
    ("VOIDED", "已作废"),
    ("CANCELLED", "已取消"),
]


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0012_project_trial_link"),
        ("iam", "0004_project_v1"),
    ]

    operations = [
        migrations.AlterField(
            model_name="project",
            name="status",
            field=models.CharField(
                choices=PROJECT_STATUS_CHOICES,
                default="WAITING_TRIAL",
                max_length=32,
            ),
        ),
        migrations.AlterField(
            model_name="projectstatushistory",
            name="from_status",
            field=models.CharField(
                blank=True,
                choices=PROJECT_STATUS_CHOICES,
                max_length=32,
            ),
        ),
        migrations.AlterField(
            model_name="projectstatushistory",
            name="to_status",
            field=models.CharField(choices=PROJECT_STATUS_CHOICES, max_length=32),
        ),
        migrations.RemoveConstraint(
            model_name="project",
            name="project_status_valid_for_nonlegacy",
        ),
        migrations.AddConstraint(
            model_name="project",
            constraint=models.CheckConstraint(
                condition=models.Q(is_legacy=True)
                | models.Q(status__in=[value for value, _label in PROJECT_STATUS_CHOICES]),
                name="project_status_valid_for_nonlegacy",
            ),
        ),
        migrations.AddField(
            model_name="projecttrial",
            name="result",
            field=models.CharField(
                blank=True,
                choices=[("SUCCESS", "成功"), ("FAILURE", "失败")],
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="projecttrial",
            name="first_result_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="projecttrial",
            name="retrospective_completed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="projecttrial",
            name="failure_reason",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="projecttrial",
            name="lessons_learned",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="projecttrial",
            name="improvement_actions",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="projecttrial",
            name="material_url",
            field=models.URLField(blank=True, max_length=2000),
        ),
        migrations.AddField(
            model_name="projecttrial",
            name="version",
            field=models.PositiveIntegerField(default=1),
        ),
        migrations.CreateModel(
            name="ProjectTrialResultRevision",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("revision", models.PositiveIntegerField()),
                (
                    "result",
                    models.CharField(
                        choices=[("SUCCESS", "成功"), ("FAILURE", "失败")],
                        max_length=16,
                    ),
                ),
                ("failure_reason", models.TextField(blank=True)),
                ("lessons_learned", models.TextField(blank=True)),
                ("improvement_actions", models.TextField(blank=True)),
                ("material_url", models.URLField(blank=True, max_length=2000)),
                ("is_correction", models.BooleanField(default=False)),
                ("reason", models.TextField(blank=True)),
                ("recorded_at", models.DateTimeField()),
                (
                    "recorded_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="trial_result_revisions",
                        to="iam.user",
                    ),
                ),
                (
                    "trial",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="result_revisions",
                        to="annotation.projecttrial",
                    ),
                ),
            ],
            options={
                "db_table": "project_trial_result_revision",
                "indexes": [
                    models.Index(
                        fields=["trial", "recorded_at"],
                        name="project_tri_trial_i_bea472_idx",
                    )
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("trial", "revision"),
                        name="project_trial_result_revision_uq",
                    )
                ],
            },
        ),
    ]
