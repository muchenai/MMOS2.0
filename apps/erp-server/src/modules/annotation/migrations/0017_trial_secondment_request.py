import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0016_trial_resource_candidates"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="TrialSecondmentRequest",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("idempotency_key", models.CharField(max_length=128)),
                ("request_hash", models.CharField(max_length=64)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("PENDING", "待处理"),
                            ("APPROVED", "已批准"),
                            ("REJECTED", "已拒绝"),
                            ("WITHDRAWN", "已撤回"),
                            ("EXPIRED", "已过期"),
                        ],
                        default="PENDING",
                        max_length=16,
                    ),
                ),
                (
                    "dispatch_status",
                    models.CharField(
                        choices=[
                            ("PENDING", "待投递"),
                            ("SENT", "已投递"),
                            ("FAILED", "投递失败"),
                            ("NOT_CONFIGURED", "未配置"),
                        ],
                        default="NOT_CONFIGURED",
                        max_length=32,
                    ),
                ),
                ("external_request_id", models.CharField(blank=True, max_length=128)),
                ("error_code", models.CharField(blank=True, max_length=64)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "candidate",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="secondment_requests",
                        to="annotation.trialresourcecandidate",
                    ),
                ),
                (
                    "person",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="trial_secondment_requests",
                        to="hr.person",
                    ),
                ),
                (
                    "requested_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="trial_secondment_requests",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "source_project",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="outgoing_trial_secondment_requests",
                        to="annotation.project",
                    ),
                ),
                (
                    "trial",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="secondment_requests",
                        to="annotation.projecttrial",
                    ),
                ),
            ],
            options={
                "db_table": "project_trial_secondment_request",
                "indexes": [
                    models.Index(
                        fields=["trial", "status", "created_at"],
                        name="trial_secondment_status_idx",
                    )
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("requested_by", "idempotency_key"),
                        name="trial_secondment_actor_key_uq",
                    ),
                    models.UniqueConstraint(
                        condition=models.Q(status__in=["PENDING", "APPROVED"]),
                        fields=("trial", "person"),
                        name="trial_secondment_active_person_uq",
                    ),
                ],
            },
        )
    ]
