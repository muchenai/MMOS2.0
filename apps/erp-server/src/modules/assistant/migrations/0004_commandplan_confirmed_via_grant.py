from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("assistant", "0003_pending_execution_reference")]

    operations = [
        migrations.AddField(
            model_name="commandplan",
            name="confirmed_via_grant",
            field=models.BooleanField(default=False),
        ),
    ]
