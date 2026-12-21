from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payroll", "0049_preserve_monthly_insurance_precision")]

    operations = [
        migrations.AlterModelOptions(
            name="payslipversion",
            options={
                "default_permissions": (),
                "permissions": [
                    ("view_payslips", "查看个人脱敏工资条"),
                    ("manage_payslips", "核对工资条及登记送达和异议"),
                    ("export_payslips", "受控导出员工工资条文件"),
                    ("export_salary_settlement", "受控导出锁账发薪与报税底表"),
                    ("view_payslip_summary", "查看工资条全月汇总（不含个人）"),
                ],
            },
        ),
        migrations.AddConstraint(
            model_name="payslipversion",
            constraint=models.UniqueConstraint(
                fields=["month", "person_id", "version"], name="pay_slip_person_ver_uniq"
            ),
        ),
        migrations.AddField(
            model_name="payslipeligibility",
            name="generation_error",
            field=models.CharField(blank=True, max_length=120),
        ),
        migrations.AddField(
            model_name="payslipeligibility",
            name="redelivery",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="payslipeligibility",
            name="as_difference",
            field=models.CharField(max_length=64, null=True),
        ),
        migrations.AddField(
            model_name="payslipexport",
            name="entity_id",
            field=models.PositiveBigIntegerField(null=True),
        ),
        migrations.AddField(
            model_name="payslipexport", name="historical", field=models.BooleanField(default=False)
        ),
        migrations.AddField(
            model_name="payslipexport",
            name="total",
            field=models.CharField(blank=True, max_length=64),
        ),
    ]
