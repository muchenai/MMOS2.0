from datetime import date

from django.db import migrations, models


def set_reference_ranges(apps, schema_editor):
    rates = (
        apps.get_model("payroll", "MonthlyCostLabelRate")
        .objects.using(schema_editor.connection.alias)
        .filter(month=date(2026, 12, 1))
    )
    bands = (
        (3500, 5000),
        (5001, 6000),
        (6001, 7200),
        (7201, 8600),
        (8601, 10200),
        (10201, 12000),
        (12001, 16200),
        (16201, 22500),
        (22501, 32000),
    )
    for i, (lower, upper) in enumerate(bands):
        rates.filter(label=f"L{i}").update(
            reference_salary_lower=lower, reference_salary_upper=upper
        )


class Migration(migrations.Migration):
    dependencies = [("payroll", "0014_seed_december_cost_rates")]
    operations = [
        migrations.AddField(
            model_name="monthlycostlabelrate",
            name="reference_salary_lower",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="monthlycostlabelrate",
            name="reference_salary_upper",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.RunPython(set_reference_ranges, migrations.RunPython.noop),
    ]
