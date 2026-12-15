from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0077_backfill_hire_date_from_probation_start"),
    ]

    operations = [
        migrations.AddField(
            model_name="personbankaccount",
            name="is_payroll_card",
            field=models.BooleanField(default=False),
        ),
        migrations.AddConstraint(
            model_name="personbankaccount",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_payroll_card", True)),
                fields=("person",),
                name="hr_person_unique_payroll_card_uq",
            ),
        ),
    ]
