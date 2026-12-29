import json
from uuid import UUID

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.management.base import BaseCommand, CommandError

from modules.annotation import services
from modules.annotation.use_cases.output_work_type_corrections import CorrectionError


class Command(BaseCommand):
    help = "预览项目产出工作类型修正。使用预检指纹执行，或指定批次回退。"

    def add_arguments(self, parser):
        parser.add_argument("--project-id", required=True, type=int)
        parser.add_argument("--actor-id", required=True, type=int)
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--apply", metavar="FINGERPRINT", help="按预检指纹执行修正")
        mode.add_argument("--rollback", type=UUID, metavar="BATCH", help="回退指定批次")

    def handle(self, *args, **options):
        actor = get_user_model().objects.filter(pk=options["actor_id"]).first()
        if actor is None:
            raise CommandError("操作人不存在")
        try:
            result = services.correct_output_work_types(
                actor,
                options["project_id"],
                expected=options["apply"],
                rollback=options["rollback"],
            )
        except (CorrectionError, PermissionDenied) as error:
            raise CommandError(str(error)) from error
        self.stdout.write(json.dumps(result, ensure_ascii=False))
        if result["failed"]:
            raise CommandError("部分记录处理失败，请核对清单")
