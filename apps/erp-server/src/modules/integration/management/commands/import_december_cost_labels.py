import json

from django.core.management.base import BaseCommand, CommandError

from modules.integration import services


class Command(BaseCommand):
    help = "预检 12 月人员标签或成本标准。--capture 冻结快照，--apply 按快照执行或重试。"

    def add_arguments(self, parser):
        parser.add_argument("--source", choices=("people", "rates"))
        group = parser.add_mutually_exclusive_group()
        group.add_argument("--capture", action="store_true")
        group.add_argument("--apply", type=int, metavar="BATCH_ID")
        group.add_argument("--issues", type=int, metavar="BATCH_ID")

    def handle(self, *args, source, capture, apply, issues, **options):
        if source is not None and (apply is not None or issues is not None):
            raise CommandError("执行或查询已冻结批次时仅传批次号")
        try:
            if apply is not None:
                result = services.apply_december_cost_batch(apply)
            elif issues is not None:
                result = services.december_cost_batch_issues(issues)
            else:
                result = services.capture_december_cost_source(source or "people", persist=capture)
        except ValueError as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(json.dumps(result, ensure_ascii=False))
