from django.db import migrations


class Migration(migrations.Migration):
    # Joins local main's ownership-review merge with origin/main's 0073 merge chain.
    dependencies = [
        ("hr", "0070_merge_ownership_review_and_monthly_cost_label"),
        ("hr", "0073_merge_20261202_1029"),
    ]

    operations = []
