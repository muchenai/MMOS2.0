import csv
from decimal import Decimal

from django.core.management.base import BaseCommand

from modules.annotation.models import OperatingWeeklyReport
from modules.annotation.use_cases.operations.numeric_policy import needs_piecework_review
from modules.annotation.use_cases.operations.sources import calculate_report


class Command(BaseCommand):
    help = "按项目、周只读比较旧计件周报与当前产出来源的金额，可重定向为 CSV"

    def handle(self, **options):
        writer = csv.writer(self.stdout, lineterminator="\n")
        writer.writerow(
            (
                "项目编号",
                "周开始",
                "周报ID",
                "计量方式",
                "原自动量",
                "新自动量",
                "原产值",
                "新产值",
                "差额",
                "核算问题",
            )
        )
        reports = (
            OperatingWeeklyReport.objects.filter(result__quantity_unit="件")
            .select_related("project")
            .order_by("project_id", "week_start")
        )
        for report in reports.iterator(chunk_size=100):
            old = report.result
            if not needs_piecework_review(old):
                continue
            new = calculate_report(report)
            before, after = old.get("output_value"), new["output_value"]
            delta = (
                Decimal(after) - Decimal(before)
                if before is not None and after is not None
                else None
            )
            writer.writerow(
                (
                    report.project.project_code,
                    report.week_start,
                    report.pk,
                    "人工核对" if report.checked_quantity not in (None, "") else "自动",
                    old.get("automatic_quantity"),
                    new["automatic_quantity"],
                    before,
                    after,
                    delta,
                    "、".join(new["issues"]),
                )
            )
