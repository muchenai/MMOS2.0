from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0006_trial_recruitment_dispatch_state"),
    ]

    operations = [
        migrations.AddIndex(
            model_name="recruitmentdemand",
            index=models.Index(
                fields=["dispatch_status", "updated_at"],
                name="trial_recruit_dispatch_idx",
            ),
        ),
    ]
