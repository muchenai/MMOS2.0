import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.migrations.exceptions import IrreversibleError


def preserve_exit_work(apps, schema_editor):
    followup = apps.get_model("hr", "TrainingAccountExit")
    if followup.objects.using(schema_editor.connection.alias).exists():
        raise IrreversibleError("Preserve account exit work before rollback.")


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0048_training_subsidy_permission"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="TrainingAccountExit",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "state",
                    models.CharField(
                        max_length=24,
                        choices=[
                            ("verify_account", "核对原开通结果"),
                            ("verify_activation", "核对账号激活状态"),
                            ("pending_cleanup", "待清理未激活账号"),
                            ("awaiting_approval", "待飞书离职审批"),
                        ],
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "account_request",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        to="hr.onboardingaccountrequest",
                    ),
                ),
                (
                    "onboarding",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="training_account_exit",
                        to="hr.pendingonboarding",
                    ),
                ),
                (
                    "requested_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
        ),
        migrations.RunPython(migrations.RunPython.noop, preserve_exit_work),
    ]
