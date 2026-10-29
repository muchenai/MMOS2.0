from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("integration", "0029_finance_approval_reads")]

    operations = [
        migrations.RemoveConstraint(
            model_name="financeapprovalrecord", name="finance_approval_cny"
        ),
        migrations.AddConstraint(
            model_name="financeapprovalrecord",
            constraint=models.CheckConstraint(
                condition=models.Q(currency__in=["CNY", "USD", "SGD", "HKD", "MYR"]),
                name="finance_approval_currency_valid",
            ),
        ),
    ]
