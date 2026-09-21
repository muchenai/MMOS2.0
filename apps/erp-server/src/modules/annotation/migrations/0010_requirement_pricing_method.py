from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("annotation", "0009_project_status_machine")]

    operations = [
        migrations.AddField(
            model_name="projectrequirement",
            name="pricing_method",
            field=models.CharField(blank=True, max_length=200),
        ),
    ]
