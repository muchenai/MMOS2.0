from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("annotation", "0126_merge_cash_balance_and_billing")]
    operations = [
        migrations.AddField(
            model_name="projectrequirement",
            name="creation_token",
            field=models.CharField(blank=True, max_length=128, null=True, unique=True),
        ),
        migrations.AddField(
            model_name="projectrequirement",
            name="creation_fingerprint",
            field=models.CharField(blank=True, max_length=64),
        ),
    ]
