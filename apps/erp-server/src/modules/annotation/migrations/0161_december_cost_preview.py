from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("annotation", "0160_project_training_214")]

    operations = [
        migrations.AddField(
            model_name="positioncostrecalculationtarget",
            name="preview_status",
            field=models.CharField(blank=True, max_length=16),
        ),
        migrations.AddField(
            model_name="positioncostrecalculationtarget",
            name="preview_result",
            field=models.JSONField(blank=True, null=True),
        ),
    ]
