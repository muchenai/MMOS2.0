from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0024_trial_dispatch_scan_indexes"),
    ]

    operations = [
        migrations.AddField(
            model_name="trialrecommendationrequest",
            name="external_provider",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="trialsecondmentrequest",
            name="external_provider",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddConstraint(
            model_name="trialrecommendationrequest",
            constraint=models.UniqueConstraint(
                condition=~models.Q(external_provider="") & ~models.Q(external_request_id=""),
                fields=("external_provider", "external_request_id"),
                name="trial_rec_external_req_uq",
            ),
        ),
        migrations.AddConstraint(
            model_name="trialsecondmentrequest",
            constraint=models.UniqueConstraint(
                condition=~models.Q(external_provider="") & ~models.Q(external_request_id=""),
                fields=("external_provider", "external_request_id"),
                name="trial_sec_external_req_uq",
            ),
        ),
    ]
