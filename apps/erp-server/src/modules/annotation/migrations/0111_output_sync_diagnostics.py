from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("annotation", "0110_merge_incentives_and_reminders")]

    operations = [
        migrations.AddField(
            model_name="projectoutputsyncjob",
            name="diagnostics",
            field=models.JSONField(default=dict, blank=True),
        ),
        migrations.AddField(
            model_name="projectoutputerror",
            name="diagnostic_detail",
            field=models.JSONField(default=dict, blank=True),
        ),
    ]
