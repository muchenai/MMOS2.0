from datetime import date
from decimal import Decimal

from django.db import migrations


def seed_december_rates(apps, schema_editor):
    rate = apps.get_model("payroll", "MonthlyCostLabelRate")
    values = {
        "L0": "363.47",
        "L1": "407.15",
        "L2": "457.73",
        "L3": "517.50",
        "L4": "586.46",
        "L5": "664.62",
        "L6": "802.56",
        "L7": "1043.93",
        "L8": "1407.15",
        "线上实习生": "182.73",
        "线下实习生": "251.33",
        "小语种实习生线上": "322.10",
        "小语种实习生线下": "347.71",
        "QA": "406.44",
        "PA": "451.77",
        "PM": "531.27",
    }
    for label, value in values.items():
        rate.objects.using(schema_editor.connection.alias).get_or_create(
            month=date(2026, 12, 1), label=label, defaults={"daily_rate": Decimal(value)}
        )


def unseed_december_rates(apps, schema_editor):
    apps.get_model("payroll", "MonthlyCostLabelRate").objects.using(
        schema_editor.connection.alias
    ).filter(month=date(2026, 12, 1), source_record_id="").delete()


class Migration(migrations.Migration):
    dependencies = [("payroll", "0013_december_cost_labels")]
    operations = [migrations.RunPython(seed_december_rates, unseed_december_rates)]
