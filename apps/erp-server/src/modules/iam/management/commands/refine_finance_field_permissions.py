import json

from django.core.exceptions import PermissionDenied
from django.core.management.base import BaseCommand, CommandError
from ninja.errors import HttpError

from modules.iam.finance_conversion_serialization import FinanceConversionJSONEncoder
from modules.iam.models import User
from modules.iam.services import apply_finance_field_permissions, preview_finance_field_permissions


class Command(BaseCommand):
    help = "只读预览财务字段来源转换；已核对指纹才能应用，不切换运行模式。"

    def add_arguments(self, parser):
        parser.add_argument("--actor-id", type=int, required=True)
        parser.add_argument("--apply-fingerprint")
        parser.add_argument("--reason", default="按已核对来源转换财务字段权限")

    def handle(self, *args, **options):
        actor = User.objects.filter(pk=options["actor_id"]).first()
        if actor is None:
            raise CommandError("Actor not found")
        try:
            result = (
                apply_finance_field_permissions(
                    actor, options["apply_fingerprint"], reason=options["reason"]
                )
                if options["apply_fingerprint"]
                else preview_finance_field_permissions(actor)
            )
        except (HttpError, PermissionDenied) as error:
            raise CommandError(str(error) or "Permission denied") from error
        self.stdout.write(
            json.dumps(result, cls=FinanceConversionJSONEncoder, ensure_ascii=False, indent=2)
        )
