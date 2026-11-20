import django.db.models.deletion
from django.db import migrations, models
from django.db.migrations.exceptions import IrreversibleError


def preserve_payables(apps, schema_editor):
    payable = apps.get_model("payroll", "TrainingSubsidyPayable")
    if payable.objects.using(schema_editor.connection.alias).exists():
        raise IrreversibleError("Preserve training payable history before rollback.")


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0047_material_education_corrections"),
        ("payroll", "0010_position_cost_import_archive"),
    ]

    operations = [
        migrations.CreateModel(
            name="TrainingSubsidyPayable",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("basis", models.CharField(max_length=24)),
                ("days", models.DecimalField(decimal_places=1, max_digits=2)),
                ("amount", models.PositiveIntegerField()),
                ("revisions", models.JSONField(blank=True, default=list)),
                ("downstream_locked_at", models.DateTimeField(blank=True, null=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "candidate",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT, to="hr.candidate"
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(days__gte=0, days__lte=2),
                        name="payroll_training_subsidy_days_range",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(amount=models.F("days") * 80),
                        name="payroll_training_subsidy_amount",
                    ),
                ]
            },
        ),
        migrations.RunPython(migrations.RunPython.noop, preserve_payables),
    ]
