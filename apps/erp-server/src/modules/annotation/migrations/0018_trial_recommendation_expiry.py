from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("annotation", "0017_trial_secondment_request")]

    operations = [
        migrations.AddField(
            model_name="trialrecommendationrequest",
            name="expires_at",
            field=models.DateTimeField(blank=True, null=True),
        )
    ]
