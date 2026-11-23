import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("hr", "0055_onboarding_attachment_versions")]

    operations = [
        migrations.CreateModel(
            name="OnboardingAnomalyDispatch",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "channel",
                    models.CharField(choices=[("INTERNAL_TODO", "MMOS待办")], max_length=24),
                ),
                ("recipient_key", models.CharField(max_length=128)),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("QUEUED", "待发送"),
                            ("SENT", "已发送"),
                            ("FAILED", "发送失败"),
                            ("BLOCKED", "接收人不可用"),
                            ("NOT_REQUIRED", "无需发送"),
                        ],
                        default="QUEUED",
                        max_length=16,
                    ),
                ),
                ("attempt_count", models.PositiveIntegerField(default=0)),
                ("queued_at", models.DateTimeField(auto_now_add=True)),
                ("last_attempt_at", models.DateTimeField(blank=True, null=True)),
                ("sent_at", models.DateTimeField(blank=True, null=True)),
                ("provider_reference", models.CharField(blank=True, max_length=256)),
                ("failure_reason", models.CharField(blank=True, max_length=300)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "anomaly",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="dispatches",
                        to="hr.onboardinganomaly",
                    ),
                ),
                (
                    "recipient_user",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="onboarding_anomaly_dispatches",
                        to="iam.user",
                    ),
                ),
            ],
            options={"default_permissions": ()},
        ),
        migrations.AddConstraint(
            model_name="onboardinganomalydispatch",
            constraint=models.UniqueConstraint(
                fields=("anomaly", "channel", "recipient_key"),
                name="hr_onboarding_anomaly_dispatch_uq",
            ),
        ),
        migrations.AddIndex(
            model_name="onboardinganomalydispatch",
            index=models.Index(fields=["state", "channel"], name="hr_onboard_dispatch_state_idx"),
        ),
        migrations.AddIndex(
            model_name="onboardinganomalydispatch",
            index=models.Index(
                fields=["recipient_user", "state"], name="hr_onboard_dispatch_user_idx"
            ),
        ),
    ]
