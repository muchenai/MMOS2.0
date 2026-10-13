from django.core.exceptions import PermissionDenied
from django.core.management.base import BaseCommand, CommandError
from ninja.errors import HttpError

from modules.iam.models import User
from modules.integration.services import initialize_directory_config


class Command(BaseCommand):
    help = "按已确认的应用、唯一租户和公司初始化同步配置，不开启业务写或审批。"

    def add_arguments(self, parser):
        parser.add_argument("--confirmed-by", type=int, required=True)
        parser.add_argument("--company-id", type=int, required=True)
        parser.add_argument("--enable-read", action="store_true")

    def handle(self, *args, **options):
        actor = User.objects.filter(pk=options["confirmed_by"]).first()
        try:
            row = initialize_directory_config(
                actor, company_id=options["company_id"], enable_read=options["enable_read"]
            )
        except PermissionDenied:
            raise CommandError("需要明确的全量同步映射权限") from None
        except HttpError as error:
            raise CommandError(error.message) from None
        self.stdout.write(f"同步配置 ID={row.pk}，版本={row.version}，权威={row.authority_mode}")
