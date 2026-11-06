import json

from django.core.exceptions import PermissionDenied
from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder
from ninja.errors import HttpError

from modules.iam.models import User
from modules.iam.services import apply_permission_refinements, preview_permission_refinements


class Command(BaseCommand):
    help = "只读预览业务权限拆分；仅在明确提供已核对指纹时写入。"

    def add_arguments(self, parser):
        parser.add_argument("--actor-id", type=int, required=True)
        parser.add_argument("--apply-fingerprint")
        parser.add_argument("--reason", default="按已核对来源拆分业务权限")

    def handle(self, *args, **options):
        actor = User.objects.filter(pk=options["actor_id"]).first()
        if actor is None:
            raise CommandError("Actor not found")
        try:
            result = (
                apply_permission_refinements(
                    actor, options["apply_fingerprint"], reason=options["reason"]
                )
                if options["apply_fingerprint"]
                else preview_permission_refinements(actor)
            )
        except (HttpError, PermissionDenied) as error:
            raise CommandError(str(error) or "Permission denied") from error
        self.stdout.write(json.dumps(result, cls=DjangoJSONEncoder, ensure_ascii=False, indent=2))
