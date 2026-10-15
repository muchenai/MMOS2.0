import json

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError

from modules.iam.models import User
from modules.integration.feishu.oauth_client import FeishuError
from modules.integration.services import prepare_hr_application


class Command(BaseCommand):
    help = "只读预览 HR 应用人员身份重建；--apply 新建独立观察配置和映射，不切换监听。"

    def add_arguments(self, parser):
        parser.add_argument("--confirmed-by", type=int, required=True)
        parser.add_argument("--source-config-id", type=int, required=True)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        actor = User.objects.filter(pk=options["confirmed_by"]).first()
        try:
            result = prepare_hr_application(
                actor,
                source_config_id=options["source_config_id"],
                apply=options["apply"],
            )
        except PermissionDenied:
            raise CommandError("hr_app_permission_denied") from None
        except (ValueError, ValidationError, IntegrityError, FeishuError):
            raise CommandError("hr_app_verification_failed_no_changes") from None
        self.stdout.write(json.dumps(result))
