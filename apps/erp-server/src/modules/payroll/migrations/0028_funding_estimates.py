import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payroll", "0026_merge_subsidies_and_drafts")]
    operations = [
        migrations.CreateModel(
            name="FundingEstimate",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("month", models.DateField()),
                ("version", models.PositiveIntegerField()),
                ("request_key", models.UUIDField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("evidence", models.JSONField()),
                ("summary", models.JSONField()),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to="iam.user"
                    ),
                ),
            ],
            options={
                "default_permissions": (),
                "permissions": [
                    ("view_funding_estimates", "查看薪资备资预估"),
                    ("generate_funding_estimates", "生成薪资备资预估快照"),
                    ("export_funding_estimates", "导出薪资备资预估汇总"),
                    ("export_salary_approval_attachment", "导出飞书薪资审批核对附件"),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("month", "version"), name="fund_est_month_version"
                    ),
                    models.UniqueConstraint(
                        fields=("actor", "month", "request_key"), name="fund_est_request"
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="FundingNotice",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("month", models.DateField()),
                (
                    "kind",
                    models.CharField(
                        choices=[("ESTIMATE", "生成备资预估"), ("APPROVAL", "回填飞书终审并锁账")],
                        max_length=10,
                    ),
                ),
                ("digest", models.CharField(blank=True, max_length=64)),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("PENDING", "待发送"),
                            ("SENT", "已发送"),
                            ("FAILED", "发送失败"),
                            ("REVOKED", "授权已撤回或待办已过期"),
                        ],
                        default="PENDING",
                        max_length=10,
                    ),
                ),
                ("attempts", models.PositiveSmallIntegerField(default=0)),
                ("failure_code", models.CharField(blank=True, max_length=48)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "recipient",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to="iam.user"
                    ),
                ),
            ],
            options={
                "default_permissions": (),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("recipient", "kind", "month", "digest"), name="fund_notice_target"
                    )
                ],
            },
        ),
        migrations.RunSQL(
            """CREATE FUNCTION payroll_funding_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'funding estimates are immutable'; END; $$;
            CREATE TRIGGER payroll_funding_no_rewrite BEFORE UPDATE OR DELETE ON payroll_fundingestimate
            FOR EACH ROW EXECUTE FUNCTION payroll_funding_immutable();""",
            "DROP TRIGGER payroll_funding_no_rewrite ON payroll_fundingestimate; DROP FUNCTION payroll_funding_immutable();",
        ),
    ]
