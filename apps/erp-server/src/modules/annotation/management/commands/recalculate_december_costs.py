from datetime import date

from django.core.management.base import BaseCommand

from modules.annotation.services import invalidate_person_cost_labels


class Command(BaseCommand):
    help = "按实际应计记录回算 2026 年 12 月的经营成本，支持重复执行。"

    def handle(self, *args, **options):
        result = invalidate_person_cost_labels(
            None, date(2026, 12, 1), until_month=date(2027, 1, 1)
        )
        self.stdout.write(
            f"已触发 {result['saved_report_count']} 份周报，"
            f"核对 {result['unsubmitted_week_count']} 个未提交项目周"
        )
