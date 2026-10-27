from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("annotation", "0084_cash_journal")]
    operations = [
        migrations.AddField(
            model_name="operatingweeklyreport",
            name="calculation_started_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
