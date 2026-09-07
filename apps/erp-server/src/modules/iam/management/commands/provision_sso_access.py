from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError

from modules.iam.services import provision_access


class Command(BaseCommand):
    help = "从管理员核对的人员资料预配无密码登录授权；不会覆盖已有工号。"

    def add_arguments(self, parser):
        parser.add_argument("--tenant-key", required=True)
        parser.add_argument("--employee-no", required=True)
        parser.add_argument("--display-name", required=True)
        parser.add_argument(
            "--administrator", action="store_true", help="显式授予系统管理员，仅用于首个管理员开通"
        )

    def handle(self, *args, **options):
        try:
            grant = provision_access(
                tenant_key=options["tenant_key"],
                employee_no=options["employee_no"],
                display_name=options["display_name"],
                administrator=options["administrator"],
            )
        except (IntegrityError, ValueError):
            raise CommandError("授权字段不合法或工号已存在；没有覆盖原授权。") from None
        self.stdout.write(self.style.SUCCESS(f"已创建无密码登录授权，内部用户 ID：{grant.user_id}"))
