from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("hr", "0068_personnel_approval_and_archive")]

    operations = [
        migrations.AddField(
            model_name="candidatenumberreservation",
            name="ownership_review",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
