from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("assistant", "0002_commandplan")]

    operations = [
        migrations.AlterField(
            model_name="commandexecution",
            name="result_reference",
            field=models.JSONField(default=dict, null=True),
        ),
    ]
