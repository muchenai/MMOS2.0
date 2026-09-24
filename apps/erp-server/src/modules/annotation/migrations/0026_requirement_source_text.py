from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0025_external_provider_namespace"),
    ]

    operations = [
        migrations.AddField(
            model_name="projectrequirement",
            name="source_text",
            field=models.TextField(blank=True),
        ),
    ]
