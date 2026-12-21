"""将已有 IAM 业务权限收窄到指定主体；未指定操作模式时不执行。"""

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from modules.payroll.services import set_payroll_entity_scope


class Command(BaseCommand):
    help = "由受信任的服务器管理员设置用户发薪或报税主体范围。不会授予业务权限。"

    def add_arguments(self, parser):
        parser.add_argument("--actor-id", type=int, required=True)
        parser.add_argument("--user-id", type=int, required=True)
        parser.add_argument("--purpose", choices=("TAX", "BANK"), required=True)
        parser.add_argument("--reason", required=True)
        actions = parser.add_mutually_exclusive_group(required=True)
        actions.add_argument("--entity-id", action="append", type=int)
        actions.add_argument("--deny-all", action="store_true")
        actions.add_argument("--inherit-all", action="store_true")

    def handle(self, *args, **options):
        actor = get_user_model().objects.filter(pk=options["actor_id"]).first()
        try:
            set_payroll_entity_scope(
                actor,
                user_id=options["user_id"],
                purpose=options["purpose"],
                entity_ids=None if options["inherit_all"] else options["entity_id"] or [],
                reason=options["reason"],
            )
        except PermissionDenied as err:
            raise CommandError("需要有效超级管理员身份") from err
        except ValidationError as err:
            raise CommandError("、".join(err.messages)) from err
        self.stdout.write(self.style.SUCCESS("主体范围已更新"))
