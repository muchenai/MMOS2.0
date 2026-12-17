"""工资条、正式底表和送达留痕。已出具快照及业务回执在 PostgreSQL 中只可追加。"""

from django.conf import settings
from django.db import migrations, models


def ident():
    return (
        "id",
        models.BigAutoField(
            auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
        ),
    )


def fk(to, **kwargs):
    return models.ForeignKey(to, on_delete=models.PROTECT, related_name="+", **kwargs)


def options(*, unique=None, **extra):
    opt = {"default_permissions": (), **extra}
    if unique:
        fields, name = unique
        opt["constraints"] = [models.UniqueConstraint(fields=fields, name=name)]
    return opt


USER = settings.AUTH_USER_MODEL
CLOSE = "payroll.payrollcloseversion"
SLIP = "payroll.payslipversion"
ENTRY = "payroll.payslipeligibility"
IMMUTABLE = [
    "payroll_payslipversion",
    "payroll_payslipcommandreceipt",
    "payroll_payslipdeliverylog",
    "payroll_payslipdispute",
]


class Migration(migrations.Migration):
    dependencies = [("payroll", "0027_salary_close"), migrations.swappable_dependency(USER)]
    operations = [
        migrations.CreateModel(
            name="PayslipVersion",
            fields=[
                ident(),
                ("close", fk(CLOSE)),
                ("person_id", models.PositiveBigIntegerField()),
                ("month", models.CharField(max_length=7)),
                ("version", models.PositiveIntegerField()),
                ("employee_groups", models.JSONField()),
                ("as_difference", models.CharField(max_length=64, blank=True)),
                ("correction_reason", models.TextField(blank=True)),
                ("employee_reason", models.CharField(max_length=500, blank=True)),
                ("generated_by", fk(USER)),
                ("generated_at", models.DateTimeField(auto_now_add=True)),
            ],
            options=options(
                unique=(["close", "person_id"], "pay_slip_version_uniq"),
                permissions=[
                    ("view_payslips", "查看个人脱敏工资条"),
                    ("manage_payslips", "核对并生成工资条、登记送达和异议"),
                    ("export_payslips", "受控导出员工工资条文件"),
                    ("export_salary_settlement", "受控导出锁账发薪与报税底表"),
                    ("view_payslip_summary", "查看工资条全月汇总（不含个人）"),
                ],
            ),
        ),
        migrations.CreateModel(
            name="PayslipEligibility",
            fields=[
                ident(),
                ("close", fk(CLOSE)),
                ("month", models.CharField(max_length=7, db_index=True)),
                ("close_version", models.PositiveIntegerField()),
                ("person_id", models.PositiveBigIntegerField()),
                ("employee_no", models.CharField(max_length=100)),
                ("name", models.CharField(max_length=200)),
                ("department", models.CharField(max_length=300, blank=True)),
                ("employment_status", models.CharField(max_length=64, blank=True)),
                ("fingerprint", models.CharField(max_length=64)),
                ("changed_groups", models.JSONField(default=list)),
                ("slip", fk(SLIP, null=True)),
                (
                    "state",
                    models.CharField(
                        max_length=16,
                        choices=[
                            ("PENDING", "待生成"),
                            ("GENERATED", "待导出"),
                            ("EXPORTED", "已导出"),
                            ("DELIVERED", "已送达"),
                            ("DISPUTED", "存在线下异议"),
                        ],
                        default="PENDING",
                    ),
                ),
            ],
            options=options(unique=(["close", "person_id"], "pay_slip_eligible_uniq")),
        ),
        migrations.CreateModel(
            name="PayslipCommandReceipt",
            fields=[
                ident(),
                ("close", fk(CLOSE)),
                ("actor", fk(USER)),
                ("key", models.UUIDField()),
                ("action", models.CharField(max_length=32)),
                ("digest", models.CharField(max_length=64)),
                ("result", models.JSONField(default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options=options(unique=(["close", "actor", "key"], "pay_slip_command_uniq")),
        ),
        migrations.CreateModel(
            name="PayslipExport",
            fields=[
                ident(),
                ("close", fk(CLOSE)),
                ("requested_by", fk(USER)),
                ("month", models.CharField(max_length=7)),
                ("kind", models.CharField(max_length=16)),
                ("file_format", models.CharField(max_length=8)),
                ("selection", models.JSONField()),
                ("config_digest", models.CharField(max_length=64, blank=True)),
                (
                    "state",
                    models.CharField(
                        max_length=16,
                        choices=[
                            ("QUEUED", "待生成"),
                            ("RUNNING", "生成中"),
                            ("READY", "可下载"),
                            ("FAILED", "生成失败"),
                        ],
                        default="QUEUED",
                    ),
                ),
                ("error_code", models.CharField(max_length=48, blank=True)),
                ("attempts", models.PositiveSmallIntegerField(default=0)),
                ("lease", models.UUIDField(null=True)),
                ("lease_until", models.DateTimeField(null=True)),
                ("storage_key", models.CharField(max_length=300, blank=True)),
                ("key_version", models.CharField(max_length=64, blank=True)),
                ("filename", models.CharField(max_length=160, blank=True)),
                ("sha256", models.CharField(max_length=64, blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options=options(),
        ),
        migrations.CreateModel(
            name="PayslipDeliveryLog",
            fields=[
                ident(),
                ("eligibility", fk(ENTRY)),
                ("slip", fk(SLIP)),
                ("actor", fk(USER)),
                ("export", fk("payroll.payslipexport", null=True)),
                ("action", models.CharField(max_length=16)),
                ("note", models.CharField(max_length=500, blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options=options(),
        ),
        migrations.CreateModel(
            name="PayslipDispute",
            fields=[
                ident(),
                ("eligibility", fk(ENTRY)),
                (
                    "slip",
                    fk(
                        SLIP,
                    ),
                ),
                ("actor", fk(USER)),
                ("action", models.CharField(max_length=16)),
                ("note", models.CharField(max_length=500)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options=options(),
        ),
        migrations.RunSQL(
            sql=(
                "CREATE TRIGGER payslip_sensitive_audit_frozen BEFORE UPDATE OR DELETE "
                "ON payroll_sensitive_audit_log FOR EACH ROW WHEN (OLD.action LIKE 'payslip.%') "
                "EXECUTE FUNCTION payroll_deny_stat_rewrite()"
            ),
            reverse_sql="DROP TRIGGER payslip_sensitive_audit_frozen ON payroll_sensitive_audit_log",
        ),
        migrations.RunSQL(
            sql=[
                f"CREATE TRIGGER payslip_no_rewrite BEFORE UPDATE OR DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION payroll_deny_stat_rewrite()"
                for table in IMMUTABLE
            ],
            reverse_sql=[
                f"DROP TRIGGER payslip_no_rewrite ON {table}" for table in reversed(IMMUTABLE)
            ],
        ),
    ]
