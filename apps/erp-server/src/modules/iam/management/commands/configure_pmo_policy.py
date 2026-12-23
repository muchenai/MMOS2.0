import json

from django.core.exceptions import PermissionDenied
from django.core.management.base import BaseCommand, CommandError

from modules.iam.models import User
from modules.iam.services import configure_pmo_policy


class Command(BaseCommand):
    help = (
        "配置 PMO 审核人策略（部门 + 角色），GRANULAR 下可用并记录审计；"
        "不授予任何权限。已指向其他部门或角色时须加 --replace。"
    )

    def add_arguments(self, parser):
        parser.add_argument("--actor-id", type=int, required=True)
        parser.add_argument("--department-id", type=int, required=True)
        parser.add_argument("--role-id", type=int, required=True)
        parser.add_argument("--reason", required=True)
        parser.add_argument("--replace", action="store_true")

    def handle(self, *args, **options):
        actor = User.objects.filter(pk=options["actor_id"]).first()
        if actor is None:
            raise CommandError("Actor not found")
        try:
            result = configure_pmo_policy(
                actor=actor,
                department_id=options["department_id"],
                role_id=options["role_id"],
                reason=options["reason"],
                replace=options["replace"],
            )
        except PermissionDenied:
            raise CommandError("An active interactive superuser is required") from None
        except ValueError as error:
            raise CommandError(str(error)) from None
        self.stdout.write(json.dumps(result, ensure_ascii=False))
