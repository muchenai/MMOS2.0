from django.db import migrations, models

STATUSES = [
    ("WAITING_TRIAL", "待试标"),
    ("TRIAL", "试标中"),
    ("TRIAL_SUCCEEDED", "试标成功"),
    ("RETROSPECTIVE", "项目复盘"),
    ("TRIAL_FAILED", "试标失败"),
    ("ENDED", "项目结束"),
    ("WAITING_QUOTE", "待报价"),
    ("QUOTING", "报价中"),
    ("ESTABLISHED", "已立项"),
    ("OPERATING", "执行中"),
    ("PAUSED", "已暂停"),
    ("DELIVERY_COMPLETED", "交付完成"),
    ("ACCEPTING", "最终验收中"),
    ("SETTLING", "结算中"),
    ("CLOSED", "已结项"),
    ("VOIDED", "已作废"),
    ("CANCELLED", "已取消"),
]


class Migration(migrations.Migration):
    dependencies = [("annotation", "0039_quotation_workflow")]

    operations = [
        migrations.AddField(
            model_name="project",
            name="execution_plan",
            field=models.TextField(blank=True),
        ),
        migrations.AlterField(
            model_name="project",
            name="status",
            field=models.CharField(choices=STATUSES, default="WAITING_TRIAL", max_length=32),
        ),
        migrations.AlterField(
            model_name="projectstatushistory",
            name="from_status",
            field=models.CharField(blank=True, choices=STATUSES, max_length=32),
        ),
        migrations.AlterField(
            model_name="projectstatushistory",
            name="to_status",
            field=models.CharField(choices=STATUSES, max_length=32),
        ),
        migrations.RemoveConstraint(
            model_name="project", name="project_status_valid_for_nonlegacy"
        ),
        migrations.AddConstraint(
            model_name="project",
            constraint=models.CheckConstraint(
                condition=models.Q(is_legacy=True)
                | models.Q(status__in=[value for value, _ in STATUSES]),
                name="project_status_valid_for_nonlegacy",
            ),
        ),
    ]
