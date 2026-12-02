from django.db import migrations


class Migration(migrations.Migration):
    # Local main and origin/main each merged the same two 0161 leaves under different names.
    dependencies = [
        ("annotation", "0162_merge_acceptance_tax_and_cost_preview"),
        ("annotation", "0162_merge_acceptance_tax_and_december_costs"),
    ]

    operations = []
