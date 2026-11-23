import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0051_onboarding_anomalies"),
        ("annotation", "0157_merge_personnel_scheduling_and_member_permissions"),
        ("iam", "0043_merge_0032_cli_instance_binding_0042_bank_permissions"),
    ]

    operations = [
        migrations.CreateModel(
            name="OnboardingHandoff",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "item_kind",
                    models.CharField(
                        choices=[("TRAINING", "培训评定"), ("ANOMALY", "入职异常")], max_length=16
                    ),
                ),
                (
                    "trigger",
                    models.CharField(
                        choices=[
                            ("RESPONSIBLE_CHANGED", "负责人变更"),
                            ("PROJECT_ENDED", "项目结束"),
                        ],
                        max_length=24,
                    ),
                ),
                ("trigger_key", models.CharField(max_length=160)),
                ("original_recipient_key", models.CharField(blank=True, max_length=128)),
                (
                    "recipient_role",
                    models.CharField(
                        choices=[("PROJECT_MANAGER", "项目负责人"), ("HR", "人事")], max_length=24
                    ),
                ),
                ("recipient_key", models.CharField(max_length=128)),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("OPEN", "待处理"),
                            ("NEEDS_REVIEW", "待核对"),
                            ("RESOLVED", "已解决"),
                        ],
                        default="NEEDS_REVIEW",
                        max_length=16,
                    ),
                ),
                ("reason", models.CharField(blank=True, max_length=300)),
                ("handoff_basis", models.CharField(max_length=128)),
                ("handed_off_at", models.DateTimeField(auto_now_add=True)),
                ("resolved_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "anomaly",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        to="hr.onboardinganomaly",
                    ),
                ),
                (
                    "candidate",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="hr.candidate"
                    ),
                ),
                (
                    "onboarding",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="hr.pendingonboarding"
                    ),
                ),
                (
                    "original_recipient_user",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="onboarding_handoff_originals",
                        to="iam.user",
                    ),
                ),
                (
                    "project",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="annotation.project"
                    ),
                ),
                (
                    "recipient_user",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="onboarding_handoff_recipients",
                        to="iam.user",
                    ),
                ),
            ],
            options={"default_permissions": ()},
        ),
        migrations.AddConstraint(
            model_name="onboardinghandoff",
            constraint=models.UniqueConstraint(
                fields=("onboarding", "item_kind", "trigger_key"),
                name="hr_onboarding_handoff_idempotency",
            ),
        ),
        migrations.AddIndex(
            model_name="onboardinghandoff",
            index=models.Index(fields=["project", "state"], name="hr_onboardi_project_2a6b8b_idx"),
        ),
        migrations.AddIndex(
            model_name="onboardinghandoff",
            index=models.Index(
                fields=["onboarding", "state"], name="hr_onboardi_onboard_6f84c1_idx"
            ),
        ),
    ]
