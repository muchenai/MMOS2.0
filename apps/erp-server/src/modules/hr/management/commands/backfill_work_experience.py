from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from ...services import backfill_work_experience_page


class Command(BaseCommand):
    help = "分页投递工作经历存量补提；出错后按上次 last_id 续跑，重复投递不会重扫已完成的记录。"

    def add_arguments(self, parser):
        parser.add_argument("--kind", choices=("person", "candidate"), required=True)
        parser.add_argument("--after-id", type=int, default=0)
        parser.add_argument("--page-size", type=int, default=200)
        parser.add_argument("--max-pages", type=int, default=0, help="0 表示扫描至本类型结束")

    def handle(self, *args, **options):
        if not settings.WORK_EXPERIENCE_ENABLED:
            raise CommandError("请先启用 WORK_EXPERIENCE_ENABLED")
        kind, last_id = options["kind"], options["after_id"]
        page_size, max_pages = options["page_size"], options["max_pages"]
        if last_id < 0 or max_pages < 0 or not 1 <= page_size <= 1000:
            raise CommandError("参数无效：page-size 必须为 1–1000，其他参数不得为负数")
        pages = 0
        while not max_pages or pages < max_pages:
            result = backfill_work_experience_page(kind=kind, after_id=last_id, limit=page_size)
            pages += 1
            last_id = result["last_id"]
            self.stdout.write(
                f"kind={kind} last_id={last_id} "
                f"scanned={result['scanned']} scheduled={result['scheduled']}"
            )
            if result["scanned"] < page_size:
                break
