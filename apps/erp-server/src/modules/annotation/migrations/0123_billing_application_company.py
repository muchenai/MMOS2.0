"""Keep pre-merge instructions unassigned; new applications freeze a proven company."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("annotation", "0122_merge_billing_applications_and_company_subjects")]

    operations = [
        migrations.AddField(
            model_name="billingapplication",
            name="company",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                to="annotation.customercompany",
            ),
        ),
        migrations.AddField(
            model_name="billingapplication",
            name="company_snapshot",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
