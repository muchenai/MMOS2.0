import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from modules.iam.models import User


class Command(BaseCommand):
    help = "招聘历史迁移预检；仅 --apply 写入，不触发飞书回写。"

    def add_arguments(self, parser):
        parser.add_argument("manifest")
        parser.add_argument("--actor", type=int, required=True)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        from modules.hr.services import import_recruitment_history

        try:
            path = Path(options["manifest"])
            if path.stat().st_size > 50 * 1024 * 1024:
                raise ValueError("迁移文件超过50MB")
            rows = json.loads(path.read_text(encoding="utf-8-sig"))
            actor = User.objects.get(pk=options["actor"])
            result = import_recruitment_history(actor, rows, apply=options["apply"])
        except (ValueError, OSError, User.DoesNotExist) as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(json.dumps(result, ensure_ascii=False))
        if any(item["result"] == "INVALID" for item in result["items"]):
            raise CommandError("存在未解决的来源映射，未执行迁移")
