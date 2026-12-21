"""每份原件只允许有一条重核链，保留所有原始文件指纹和旧版税单。"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payroll", "0052_filed_tax_results")]

    operations = [
        migrations.AddField(
            model_name="payrollstatutoryfile",
            name="reverified_from",
            field=models.ForeignKey(
                null=True,
                on_delete=models.PROTECT,
                related_name="reverifications",
                to="payroll.payrollstatutoryfile",
            ),
        ),
        migrations.RemoveConstraint(model_name="payrollstatutoryfile", name="stat_file_claim_once"),
        migrations.AddConstraint(
            model_name="payrollstatutoryfile",
            constraint=models.UniqueConstraint(
                fields=("fingerprint",),
                condition=models.Q(claimed=True, reverified_from__isnull=True),
                name="stat_file_claim_once",
            ),
        ),
        migrations.AddConstraint(
            model_name="payrollstatutoryfile",
            constraint=models.UniqueConstraint(
                fields=("reverified_from",),
                condition=models.Q(claimed=True, reverified_from__isnull=False),
                name="stat_file_reverified_once",
            ),
        ),
    ]
