import django.db.models.deletion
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
    ("ACCEPTING", "最终验收中"),
    ("SETTLING", "结算中"),
    ("CLOSED", "已结项"),
    ("VOIDED", "已作废"),
    ("CANCELLED", "已取消"),
]


class Migration(migrations.Migration):
    dependencies = [("annotation", "0038_projectquote_quote_new_status_valid_and_more")]
    operations = [
        migrations.AddField(
            "project", "commercial_workflow_version", models.PositiveSmallIntegerField(default=1)
        ),
        migrations.AddField(
            "projectquote",
            "previous_quote",
            models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                to="annotation.projectquote",
            ),
        ),
        migrations.AddField(
            "projectquote",
            "submit_idempotency_key",
            models.CharField(max_length=128, null=True, blank=True),
        ),
        migrations.AddField(
            "projectquote", "submit_request_hash", models.CharField(max_length=64, blank=True)
        ),
        migrations.AlterModelOptions(
            "projectquote",
            {
                "permissions": [
                    ("view_quotation", "查看报价"),
                    ("change_quotation", "编辑提交报价"),
                    ("review_quotation", "审核报价"),
                ]
            },
        ),
        migrations.AlterField(
            "project",
            "status",
            models.CharField(choices=STATUSES, default="WAITING_TRIAL", max_length=32),
        ),
        migrations.AlterField(
            "projectstatushistory",
            "from_status",
            models.CharField(blank=True, choices=STATUSES, max_length=32),
        ),
        migrations.AlterField(
            "projectstatushistory", "to_status", models.CharField(choices=STATUSES, max_length=32)
        ),
        migrations.RemoveConstraint("project", "project_status_valid_for_nonlegacy"),
        migrations.AddConstraint(
            "project",
            models.CheckConstraint(
                condition=models.Q(is_legacy=True)
                | models.Q(status__in=[value for value, _ in STATUSES]),
                name="project_status_valid_for_nonlegacy",
            ),
        ),
        migrations.AddConstraint(
            "project",
            models.CheckConstraint(
                condition=models.Q(commercial_workflow_version__in=[1, 2]),
                name="project_commercial_workflow_valid",
            ),
        ),
        migrations.AddConstraint(
            "projectquote",
            models.UniqueConstraint(
                fields=["submitted_by", "submit_idempotency_key"],
                condition=models.Q(is_legacy=False),
                name="quote_submit_actor_key_uq",
            ),
        ),
    ]
