"""读取本地脱敏文件，执行候选人副本补采预检。"""

import json
from datetime import date
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from ... import services
from ...use_cases.candidate_intake import CandidateSupplementCriteria


class Command(BaseCommand):
    help = "预检本地脱敏候选人记录，可按到岗日期区间确认补采。"

    def add_arguments(self, parser):
        parser.add_argument("file", type=Path)
        parser.add_argument("--actor-id", type=int, required=True)
        parser.add_argument("--arrival-from", type=date.fromisoformat, required=True)
        parser.add_argument("--arrival-through", type=date.fromisoformat, required=True)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        users = get_user_model()
        try:
            actor = users.objects.get(pk=options["actor_id"], is_active=True)
            records = json.loads(options["file"].read_text(encoding="utf-8"))
            if not isinstance(records, list):
                raise ValueError("输入文件须包含记录数组")
            criteria = CandidateSupplementCriteria(
                arrival_from=options["arrival_from"], arrival_through=options["arrival_through"]
            )
            results = services.supplement_candidate_copy(
                actor, records, criteria=criteria, apply=options["apply"]
            )
        except (OSError, ValueError, users.DoesNotExist) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(results, ensure_ascii=False))
