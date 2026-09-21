from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0007_trial_dispatch_scan_index"),
    ]

    operations = [
        migrations.AddField(
            model_name="recruitmentdemand",
            name="external_provider",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddConstraint(
            model_name="recruitmentdemand",
            constraint=models.UniqueConstraint(
                condition=~models.Q(external_provider="") & ~models.Q(external_request_id=""),
                fields=("external_provider", "external_request_id"),
                name="trial_hire_external_req_uq",
            ),
        ),
    ]
