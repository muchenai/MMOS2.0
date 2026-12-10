from django.db import migrations
from django.db.models import F


def backfill_hire_date_from_probation_start(apps, schema_editor):
    Person = apps.get_model("hr", "Person")
    Person.objects.filter(
        hire_date__isnull=True,
        probation_start_date__isnull=False,
    ).update(hire_date=F("probation_start_date"))


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0076_person_salary_bank_permissions"),
    ]

    operations = [
        migrations.RunPython(backfill_hire_date_from_probation_start, migrations.RunPython.noop),
    ]
