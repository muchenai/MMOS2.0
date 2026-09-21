import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0015_trial_recommendation_request"),
        ("hr", "0003_project_v1"),
    ]

    operations = [
        migrations.AddField(
            model_name="trialrecommendationrequest",
            name="completed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="trialrecommendationrequest",
            name="result_hash",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="trialrecommendationrequest",
            name="result_key",
            field=models.CharField(blank=True, max_length=128),
        ),
        migrations.CreateModel(
            name="TrialResourceCandidate",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                (
                    "source_pool",
                    models.CharField(
                        choices=[("IDLE", "空闲人员池"), ("OTHER_PROJECT", "其他项目人员")],
                        max_length=32,
                    ),
                ),
                ("stable_subject_key", models.CharField(max_length=128)),
                ("display_name_snapshot", models.CharField(max_length=128)),
                ("employee_no_snapshot", models.CharField(blank=True, max_length=64)),
                (
                    "status",
                    models.CharField(
                        choices=[("AVAILABLE", "可选"), ("EXPIRED", "已过期")],
                        default="AVAILABLE",
                        max_length=16,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "person",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="trial_resource_candidates",
                        to="hr.person",
                    ),
                ),
                (
                    "recommendation_request",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="candidates",
                        to="annotation.trialrecommendationrequest",
                    ),
                ),
                (
                    "source_project",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="trial_resource_candidates",
                        to="annotation.project",
                    ),
                ),
            ],
            options={
                "db_table": "project_trial_resource_candidate",
                "indexes": [
                    models.Index(
                        fields=["recommendation_request", "status"],
                        name="trial_candidate_request_idx",
                    )
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("recommendation_request", "person"),
                        name="trial_candidate_request_person_uq",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("source_pool", "IDLE"),
                            source_project__isnull=True,
                        )
                        | models.Q(
                            ("source_pool", "OTHER_PROJECT"),
                            source_project__isnull=False,
                        ),
                        name="trial_candidate_source_ck",
                    ),
                ],
            },
        ),
    ]
