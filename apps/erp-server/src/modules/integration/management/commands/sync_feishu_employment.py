import json

from django.core.exceptions import PermissionDenied
from django.core.management.base import BaseCommand, CommandError
from ninja.errors import HttpError

from modules.iam.models import User
from modules.integration import services
from modules.integration.feishu.oauth_client import FeishuError


class Command(BaseCommand):
    help = "按明确的通讯录应用账号状态预览/同步任职标记；不创建人员、账号或身份映射"

    def add_arguments(self, parser):
        parser.add_argument("--actor-id", type=int, required=True)
        parser.add_argument("--batch-key", required=True)
        parser.add_argument("--app-profile", choices=("directory", "hr"), default="directory")
        parser.add_argument("--apply-digest", help="传入预览摘要才应用；会重新读取并核验")

    def handle(self, *args, **options):
        try:
            actor = User.objects.get(pk=options["actor_id"])
            result = services.sync_feishu_employment(
                actor,
                batch_key=options["batch_key"],
                expected_digest=options["apply_digest"],
                app_profile=options["app_profile"],
            )
        except (User.DoesNotExist, PermissionDenied):
            raise CommandError("需要有效且具备人员管理权限的管理员") from None
        except FeishuError as error:
            raise CommandError(str(error)) from None
        except HttpError as error:
            raise CommandError(str(error.message)) from None
        self.stdout.write(json.dumps(result, ensure_ascii=False))
