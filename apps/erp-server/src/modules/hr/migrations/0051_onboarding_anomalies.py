import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0050_person_sensitive_permissions"),
        ("iam", "0043_merge_0032_cli_instance_binding_0042_bank_permissions"),
    ]

    operations = [
        migrations.CreateModel(
            name="OnboardingAnomaly",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("ACCOUNT_UNACTIVATED", "企业账号未激活"),
                            ("CONTRACT_UNSIGNED", "合同未签"),
                            ("MATERIAL_INCOMPLETE", "入职资料不全"),
                        ],
                        max_length=32,
                    ),
                ),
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
                (
                    "recipient_role",
                    models.CharField(
                        choices=[
                            ("PROJECT_MANAGER", "项目经理"),
                            ("DEPARTMENT_MANAGER", "部门经理"),
                            ("HR", "人事"),
                        ],
                        max_length=24,
                    ),
                ),
                ("recipient_key", models.CharField(max_length=128)),
                ("reminder_date", models.DateField()),
                ("priority", models.BooleanField(default=False)),
                ("reason", models.CharField(blank=True, max_length=300)),
                ("handoff_basis", models.CharField(blank=True, max_length=128)),
                ("resolved_at", models.DateTimeField(blank=True, null=True)),
                ("evaluated_at", models.DateTimeField(auto_now=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "onboarding",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="anomalies",
                        to="hr.pendingonboarding",
                    ),
                ),
                (
                    "recipient_user",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        to="iam.user",
                    ),
                ),
            ],
            options={
                "default_permissions": (),
                "indexes": [
                    models.Index(
                        fields=["onboarding", "state"], name="hr_onboardi_onboard_1ddcca_idx"
                    ),
                    models.Index(
                        fields=["reminder_date", "state"], name="hr_onboardi_reminde_06f8e3_idx"
                    ),
                ],
            },
        ),
        migrations.AddConstraint(
            model_name="onboardinganomaly",
            constraint=models.UniqueConstraint(
                fields=("onboarding", "kind", "recipient_key", "reminder_date"),
                name="hr_onboarding_anomaly_idempotency",
            ),
        ),
    ]
