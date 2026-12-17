"""薪资领用或补充发放已有真实事实时，不可逆向删表。"""

from django.db import migrations
from django.db.migrations.exceptions import IrreversibleError


def preserve_published_facts(apps, schema_editor):
    alias = schema_editor.connection.alias
    if any(
        apps.get_model("payroll", name).objects.using(alias).exists()
        for name in ("PayrollSourceClaim", "ProfitCommissionCompletion")
    ):
        raise IrreversibleError("已有薪资来源认领或已确认绩效补充，禁止降级；须保留过账历史。")


class Migration(migrations.Migration):
    dependencies = [("payroll", "0043_whole_tax_successors")]
    operations = [migrations.RunPython(migrations.RunPython.noop, preserve_published_facts)]
