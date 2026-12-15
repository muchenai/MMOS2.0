from itertools import batched
from time import sleep

from django.core.management.base import BaseCommand, CommandError

from modules.integration import services


class Command(BaseCommand):
    help = "预览在职员工飞书工作头像覆盖情况。--apply 补缺，--person-id 配合 --refresh 刷新单人。"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--person-id", type=int)
        parser.add_argument("--refresh", action="store_true")

    def handle(self, *, apply, person_id, refresh, **options):
        if refresh and not person_id:
            raise CommandError("手动刷新须指定 --person-id")
        total, eligible, missing = services.avatar_backfill_scope(person_id)
        self.stdout.write(
            f"employed={total} eligible={len(eligible)} missing={len(missing)} "
            f"skipped={total - len(eligible)}"
        )
        if person_id is not None and not eligible:
            raise CommandError("未找到身份可核验的在职人员")
        if not apply:
            return
        updated = unchanged = 0
        failed = []
        for batch in batched(eligible if refresh else missing, 50, strict=False):
            pending = list(batch)
            for attempt in range(3):
                if attempt:
                    sleep(attempt * 2)
                result = services.refresh_avatars(pending, force=refresh)
                updated += result["updated"]
                unchanged += result["unchanged"]
                pending = result["failed"]
                if not pending:
                    break
            failed.extend(pending)
        self.stdout.write(f"updated={updated} unchanged={unchanged} failed={len(failed)}")
        if failed:
            raise CommandError(
                "部分头像获取失败，可重跑补缺。内部人员 ID " + ",".join(map(str, failed))
            )
