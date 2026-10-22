from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0069_attendancebatch_monthlyattendancesubmission_batch_and_more")
    ]

    operations = [
        migrations.AddField(
            model_name="acceptancebatch",
            name="creation_key",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="acceptancebatch",
            name="creation_hash",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddConstraint(
            model_name="acceptancebatch",
            constraint=models.UniqueConstraint(
                condition=~models.Q(creation_key=""),
                fields=("recorded_by", "creation_key"),
                name="acceptance_actor_creation_key_uq",
            ),
        ),
    ]
