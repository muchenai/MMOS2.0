"""已确认的申报分项与个税结果建立关联。历史整月及分段税单保留原核验方式。"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payroll", "0051_tax_filing")]

    operations = [
        migrations.AddField(
            model_name="payrollstatutoryrow",
            name="income_project",
            field=models.CharField(blank=True, max_length=128),
        ),
        migrations.AddField(
            model_name="payrollstatutoryrow",
            name="filing_hints",
            field=models.JSONField(default=dict),
        ),
        migrations.AddField(
            model_name="payrollstatutoryrow",
            name="filing_part_id",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="payrollstatutoryrow",
            name="filing_predecessor",
            field=models.OneToOneField(
                null=True,
                on_delete=models.PROTECT,
                related_name="filing_successor",
                to="payroll.payrollstatutoryrow",
            ),
        ),
        *[
            migrations.AddField(
                model_name=target,
                name="filing_version",
                field=models.ForeignKey(
                    null=True,
                    on_delete=models.PROTECT,
                    related_name="+",
                    to="payroll.taxfilingversion",
                ),
            )
            for target in ("payrollstatutoryrow", "payrolltaxwaiver")
        ],
        migrations.AddConstraint(
            model_name="payrollstatutoryrow",
            constraint=models.UniqueConstraint(
                fields=("filing_version", "filing_part_id"),
                condition=models.Q(filing_version__isnull=False, filing_predecessor__isnull=True),
                name="stat_filing_part_original",
            ),
        ),
    ]
