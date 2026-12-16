from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("payroll", "0021_loop3_notices_and_issue_resolution")]

    operations = [
        migrations.AlterModelOptions(
            name="payrollbatch",
            options={"permissions": [("view_monthly_salary_trial", "查看月薪只读试算")]},
        ),
    ]
