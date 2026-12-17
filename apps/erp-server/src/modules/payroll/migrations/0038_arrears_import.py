"""补发表的来源文件与具体调整修订一一留痕，不覆盖历史月份或已有手录。"""

from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payroll", "0037_close_preflight_notices")]
    operations = [
        migrations.CreateModel(
            name="PayrollArrearsImport",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("key", models.UUIDField()),
                ("source_sha256", models.CharField(max_length=64)),
                ("row_count", models.PositiveIntegerField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "actor",
                    models.ForeignKey(
                        to=settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
                    ),
                ),
                (
                    "draft",
                    models.ForeignKey(to="payroll.monthlypayrolldraft", on_delete=models.PROTECT),
                ),
            ],
            options={
                "default_permissions": (),
                "permissions": [("import_salary_arrears", "按标准补发表导入月薪补发")],
                "constraints": [
                    models.UniqueConstraint(fields=("actor", "key"), name="arrears_actor_key"),
                    models.UniqueConstraint(
                        fields=("draft", "source_sha256"), name="arrears_draft_file"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(row_count__gt=0), name="arrears_nonempty"
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="PayrollArrearsImportLine",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("source_row", models.PositiveIntegerField()),
                ("ar_excel_formula", models.CharField(blank=True, max_length=1024)),
                ("as_excel_formula", models.CharField(blank=True, max_length=1024)),
                (
                    "adjustment",
                    models.OneToOneField(
                        to="payroll.monthlysalaryadjustment", on_delete=models.PROTECT
                    ),
                ),
                (
                    "batch",
                    models.ForeignKey(
                        to="payroll.payrollarrearsimport",
                        on_delete=models.PROTECT,
                        related_name="lines",
                    ),
                ),
            ],
            options={
                "default_permissions": (),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("batch", "source_row"), name="arrears_batch_row"
                    )
                ],
            },
        ),
        migrations.RunSQL(
            sql=[
                f"CREATE TRIGGER arrears_immutable BEFORE UPDATE OR DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION payroll_deny_stat_rewrite()"
                for table in ("payroll_payrollarrearsimport", "payroll_payrollarrearsimportline")
            ],
            reverse_sql=[
                f"DROP TRIGGER arrears_immutable ON {table}"
                for table in ("payroll_payrollarrearsimportline", "payroll_payrollarrearsimport")
            ],
        ),
    ]
