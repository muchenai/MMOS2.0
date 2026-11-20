import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("hr", "0045_formal_registration_due")]
    operations = [
        migrations.CreateModel(
            name="OnboardingSigningReceipt",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("source_record_key", models.CharField(max_length=192, unique=True)),
                ("task_id", models.CharField(max_length=128, unique=True)),
                ("candidate_source_key", models.CharField(max_length=255)),
                ("employee_no", models.CharField(max_length=64)),
                ("recruitment_number", models.CharField(max_length=128)),
                (
                    "state",
                    models.CharField(
                        max_length=12, choices=[("unsigned", "签署中"), ("signed", "已签署")]
                    ),
                ),
                ("lookup_missing", models.BooleanField(default=False)),
                ("observed_at", models.DateTimeField()),
                ("applied_at", models.DateTimeField(null=True)),
                (
                    "onboarding",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="signing_receipt",
                        to="hr.pendingonboarding",
                    ),
                ),
            ],
            options={"default_permissions": ()},
        ),
    ]
