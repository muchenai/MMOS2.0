from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("hr", "0026_merge_20261112_1028")]

    operations = [
        migrations.AddField(
            model_name="candidate",
            name="source_key",
            field=models.CharField(blank=True, max_length=255, null=True, unique=True),
        ),
    ]
