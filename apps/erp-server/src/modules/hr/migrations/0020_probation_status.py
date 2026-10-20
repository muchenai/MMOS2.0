from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("hr", "0019_approval_transfer_guard")]

    operations = [
        migrations.AddField(
            model_name="person",
            name="probation_status",
            field=models.CharField(
                choices=[("UNKNOWN", "未确认"), ("PROBATION", "试用期"), ("REGULAR", "已转正")],
                default="UNKNOWN",
                max_length=16,
            ),
        ),
        migrations.AddConstraint(
            model_name="person",
            constraint=models.CheckConstraint(
                condition=models.Q(probation_status__in=["UNKNOWN", "PROBATION", "REGULAR"]),
                name="person_probation_status_allowed",
            ),
        ),
    ]
