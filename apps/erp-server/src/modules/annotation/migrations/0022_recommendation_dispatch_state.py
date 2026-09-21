from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("annotation", "0021_recruited_person_secondment_source")]

    operations = [
        migrations.AddField(
            model_name="trialrecommendationrequest",
            name="dispatch_status",
            field=models.CharField(
                choices=[
                    ("PENDING", "待投递"),
                    ("SENDING", "投递中"),
                    ("SENT", "已投递"),
                    ("FAILED", "投递失败"),
                    ("NOT_CONFIGURED", "未配置"),
                ],
                default="NOT_CONFIGURED",
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="trialrecommendationrequest",
            name="external_request_id",
            field=models.CharField(blank=True, max_length=128),
        ),
        migrations.AlterField(
            model_name="trialsecondmentrequest",
            name="dispatch_status",
            field=models.CharField(
                choices=[
                    ("PENDING", "待投递"),
                    ("SENDING", "投递中"),
                    ("SENT", "已投递"),
                    ("FAILED", "投递失败"),
                    ("NOT_CONFIGURED", "未配置"),
                ],
                default="NOT_CONFIGURED",
                max_length=32,
            ),
        ),
    ]
