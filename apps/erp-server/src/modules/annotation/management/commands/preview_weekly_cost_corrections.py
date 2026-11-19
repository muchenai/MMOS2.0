import csv
from fractions import Fraction

from django.core.management.base import BaseCommand

from modules.annotation.models import OperatingWeeklyReport
from modules.annotation.use_cases.operations.recalculation import legacy_payment_cost_filter
from modules.annotation.use_cases.operations.sources import amount_text, calculate_report


class Command(BaseCommand):
    help = "只读列出受项目付款影响的历史周报，对比已保存成本和当前理论成本"

    def handle(self, **options):
        writer = csv.writer(self.stdout, lineterminator="\n")
        writer.writerow(
            ("项目编号", "周开始", "周报ID", "原成本", "新理论成本", "差额", "核算问题")
        )
        reports = (
            OperatingWeeklyReport.objects.filter(legacy_payment_cost_filter())
            .select_related("project")
            .order_by("project_id", "week_start")
        )
        for report in reports.iterator(chunk_size=100):
            fresh = calculate_report(report)
            old, new = report.result.get("total_cost"), fresh["total_cost"]
            delta = (
                None if old is None or new is None else amount_text(Fraction(new) - Fraction(old))
            )
            writer.writerow(
                (
                    report.project.project_code,
                    report.week_start,
                    report.pk,
                    old,
                    new,
                    delta,
                    "、".join(fresh["issues"]),
                )
            )
