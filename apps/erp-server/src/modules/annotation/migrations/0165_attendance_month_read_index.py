from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("annotation", "0164_retire_project_attendance")]

    operations = [
        migrations.AddIndex(
            model_name="attendancemonthchange",
            index=models.Index(
                fields=["status", "finished_at"],
                condition=models.Q(kind="ONLINE"),
                name="att_month_read_finished_idx",
            ),
        ),
    ]
