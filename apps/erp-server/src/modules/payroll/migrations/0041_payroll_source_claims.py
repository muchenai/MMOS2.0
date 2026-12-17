from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payroll", "0040_whole_tax_revisions")]
    operations = [
        migrations.CreateModel(
            name="PayrollSourceClaim",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("group", models.CharField(max_length=12)),
                ("detail_key", models.CharField(max_length=160)),
                ("source_month", models.DateField()),
                ("recurring", models.BooleanField(default=False)),
                (
                    "first_row",
                    models.ForeignKey(on_delete=models.PROTECT, to="payroll.payrollcloserow"),
                ),
            ],
            options={
                "default_permissions": (),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("group", "detail_key"), name="salary_source_detail_once"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            group__in=("benefits", "insurance"), source_month__day=1
                        ),
                        name="salary_source_claim_valid",
                    ),
                ],
            },
        ),
        migrations.RunSQL(
            "CREATE TRIGGER salary_source_claim_fixed BEFORE UPDATE OR DELETE ON payroll_payrollsourceclaim "
            "FOR EACH ROW EXECUTE FUNCTION payroll_deny_stat_rewrite()",
            reverse_sql="DROP TRIGGER salary_source_claim_fixed ON payroll_payrollsourceclaim",
        ),
    ]
