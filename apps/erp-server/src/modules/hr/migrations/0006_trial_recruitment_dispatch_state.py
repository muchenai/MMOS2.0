from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0005_trial_recruitment_people"),
    ]

    operations = [
        migrations.AlterField(
            model_name="recruitmentdemand",
            name="dispatch_status",
            field=models.CharField(
                blank=True,
                choices=[
                    ("PENDING", "待投递"),
                    ("SENDING", "投递中"),
                    ("SENT", "已投递"),
                    ("FAILED", "投递失败"),
                    ("NOT_CONFIGURED", "未配置"),
                ],
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="recruitmentdemand",
            name="external_request_id",
            field=models.CharField(blank=True, max_length=128),
        ),
        migrations.AddField(
            model_name="recruitmentdemand",
            name="attempt_count",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="recruitmentdemand",
            name="last_error_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
