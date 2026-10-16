from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("annotation", "0061_merge_signing_names_and_delivery")]
    operations = [
        migrations.AddField(
            model_name="projectoutputconfiguration",
            name="field_mapping",
            field=models.JSONField(blank=True, default=dict),
        )
    ]
