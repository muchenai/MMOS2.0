from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("integration", "0041_merge_20261112_1028")]
    operations = [
        migrations.AddField(
            model_name="financeapprovalrecord",
            name="source_applicant_open_id",
            field=models.CharField(max_length=128, blank=True, default=""),
        )
    ]
