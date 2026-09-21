from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0022_recommendation_dispatch_state"),
    ]

    operations = [
        migrations.AddField(
            model_name="trialsecondmentrequest",
            name="attempt_count",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="trialsecondmentrequest",
            name="last_error_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
