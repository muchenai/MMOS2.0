import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("annotation", "0018_trial_recommendation_expiry")]

    operations = [
        migrations.AlterField(
            model_name="trialsecondmentrequest",
            name="source_project",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="outgoing_trial_secondment_requests",
                to="annotation.project",
            ),
        )
    ]
