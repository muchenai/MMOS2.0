import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0014_trial_result_revision_immutable"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="TrialRecommendationRequest",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                (
                    "pool",
                    models.CharField(
                        choices=[("IDLE", "空闲人员池"), ("OTHER_PROJECT", "其他项目人员")],
                        max_length=32,
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("PENDING", "待发送"),
                            ("RUNNING", "处理中"),
                            ("SUCCEEDED", "已完成"),
                            ("FAILED", "失败"),
                            ("NOT_CONFIGURED", "未配置"),
                        ],
                        max_length=32,
                    ),
                ),
                ("idempotency_key", models.CharField(max_length=128)),
                ("request_hash", models.CharField(max_length=64)),
                ("candidate_count", models.PositiveIntegerField(default=0)),
                ("attempt_count", models.PositiveIntegerField(default=0)),
                ("error_code", models.CharField(blank=True, max_length=64)),
                ("last_error_at", models.DateTimeField(blank=True, null=True)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "requested_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="trial_recommendation_requests",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "trial",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="recommendation_requests",
                        to="annotation.projecttrial",
                    ),
                ),
            ],
            options={
                "db_table": "project_trial_recommendation_request",
                "indexes": [
                    models.Index(
                        fields=["trial", "status", "created_at"],
                        name="trial_req_status_time_idx",
                    )
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("requested_by", "idempotency_key"),
                        name="trial_recommendation_actor_key_uq",
                    )
                ],
            },
        )
    ]
