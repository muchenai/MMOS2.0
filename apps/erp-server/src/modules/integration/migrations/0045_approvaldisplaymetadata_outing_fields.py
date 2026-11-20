from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("integration", "0044_candidate_source_modified_time")]

    operations = [
        migrations.AddField(
            model_name="approvaldisplaymetadata",
            name="outing_fields",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
