from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("integration", "0033_contractsyncjob_history_error_count_and_more"),
    ]

    operations = [
        AddIndexConcurrently(
            model_name="integrationinboxevent",
            index=models.Index(
                fields=["config", "instance_code", "-event_version", "-id"],
                name="inbox_approval_latest_idx",
            ),
        ),
    ]
