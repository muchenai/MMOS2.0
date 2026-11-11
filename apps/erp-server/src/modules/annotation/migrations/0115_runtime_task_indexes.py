"""Access paths for current task states and bounded recent completion summaries."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("annotation", "0114_external_people_permissions")]
    operations = [
        migrations.AddIndex(
            model_name="projectoutputsyncjob",
            index=models.Index(fields=["status", "finished_at"], name="out_job_state_finished_idx"),
        ),
        migrations.AddIndex(
            model_name="attendancebatch",
            index=models.Index(
                fields=["read_status", "finished_at"], name="att_batch_state_finished_idx"
            ),
        ),
        migrations.AddIndex(
            model_name="monthlyattendancesubmission",
            index=models.Index(
                fields=["read_status", "finished_at"], name="att_sub_state_finished_idx"
            ),
        ),
    ]
