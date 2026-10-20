from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("integration", "0022_person_link_execution_receipts")]
    operations = [
        migrations.AddField(
            model_name="personidentitylinkitem",
            name="display_refresh_context",
            field=models.JSONField(default=dict),
        ),
    ]
