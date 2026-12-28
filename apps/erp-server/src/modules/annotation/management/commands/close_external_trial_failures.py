import json

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.management.base import BaseCommand, CommandError

from modules.annotation import services


class Command(BaseCommand):
    help = "升级前预检旧外因确认与驳回补证。显式指定 --apply 时仅结束核对通过的试标。"

    def add_arguments(self, parser):
        parser.add_argument("--actor-id", type=int, required=True)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        actor = get_user_model().objects.filter(pk=options["actor_id"]).first()
        if not actor:
            raise CommandError("操作人不存在")
        try:
            result = services.close_external_trial_failures(actor=actor, apply=options["apply"])
        except PermissionDenied as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(result, ensure_ascii=False))
        if result["issues"]:
            raise CommandError("存在未处理的外因记录，请核对异常清单并重新预检")
