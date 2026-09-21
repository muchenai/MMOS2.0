from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0023_secondment_dispatch_attempts"),
    ]

    operations = [
        migrations.AddIndex(
            model_name="trialrecommendationrequest",
            index=models.Index(
                fields=["dispatch_status", "updated_at"],
                name="trial_rec_dispatch_time_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="trialsecondmentrequest",
            index=models.Index(
                fields=["dispatch_status", "updated_at"],
                name="trial_sec_dispatch_time_idx",
            ),
        ),
    ]
