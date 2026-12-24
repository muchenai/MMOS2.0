"""安全分批清理飞书审批轮询产生的历史冗余 API_CONFIRMED 事件。"""

from __future__ import annotations

from django.core.management.base import BaseCommand

from modules.integration.use_cases.approval_event_pruning import prune_redundant_approval_events


class Command(BaseCommand):
    help = "安全清理纯轮询产生的冗余 API_CONFIRMED 审批事件（默认 dry-run，不删除数据）。"

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            default=False,
            help="仅统计可清理数量，不执行删除（默认行为）。",
        )
        parser.add_argument(
            "--apply",
            action="store_true",
            default=False,
            help="实际按批删除冗余的 API_CONFIRMED 事件。",
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=5000,
            help="每批删除条数（默认 5000，范围 1~50000）。",
        )

    def handle(self, *args, **options):
        apply_changes = bool(options["apply"]) and not bool(options["dry_run"])
        result = prune_redundant_approval_events(
            apply=apply_changes,
            batch_size=options["batch_size"],
        )
        self.stdout.write(
            f"[{result['mode']}] scanned_instances={result['scanned_instances']} "
            f"redundant_count={result['redundant_count']} "
            f"deleted_count={result['deleted_count']} batches={result['batches']}"
        )
