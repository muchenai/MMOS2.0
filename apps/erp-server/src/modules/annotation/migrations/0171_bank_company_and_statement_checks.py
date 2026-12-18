import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0170_merge_personnel_digest_and_feishu_master_sync"),
        ("payroll", "0017_loop1_foundation"),
    ]

    operations = [
        migrations.AddField(
            model_name="bankaccount",
            name="company",
            field=models.ForeignKey(
                to="payroll.payrollentity",
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
            ),
        ),
        migrations.AddField(
            model_name="bankimportrow",
            name="has_time",
            field=models.BooleanField(null=True),
        ),
        migrations.AddField(
            model_name="bankimportrow",
            name="system_balance",
            field=models.DecimalField(decimal_places=2, max_digits=18, null=True),
        ),
        migrations.RemoveConstraint(
            model_name="bankimportbatch",
            name="bank_import_file_uq",
        ),
        migrations.AddConstraint(
            model_name="bankimportbatch",
            constraint=models.UniqueConstraint(
                fields=["account", "file_hash"],
                condition=~models.Q(status="CANCELLED"),
                name="bank_import_active_file_uq",
            ),
        ),
    ]
