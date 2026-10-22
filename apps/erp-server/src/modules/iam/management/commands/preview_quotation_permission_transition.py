import json
from pathlib import Path

from django.core.exceptions import PermissionDenied
from django.core.management.base import BaseCommand, CommandError
from ninja.errors import HttpError

from modules.iam.models import User
from modules.iam.services import (
    apply_quotation_permission_transition,
    preview_quotation_permission_transition,
)


class Command(BaseCommand):
    help = "预览报价权限来源；仅 --apply 配合操作者、原预览指纹与明确变更文件才应用限制"

    def add_arguments(self, parser):
        parser.add_argument("--actor-id", type=int, required=True)
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--fingerprint")
        parser.add_argument("--changes-file", type=Path)

    def handle(self, *args, **options):
        actor = User.objects.filter(pk=options["actor_id"]).first()
        try:
            if options["apply"]:
                if not options["fingerprint"] or not options["changes_file"]:
                    raise CommandError("--apply 必须提供已接受的 --fingerprint 与 --changes-file")
                changes = json.loads(options["changes_file"].read_text(encoding="utf-8-sig"))
                result = apply_quotation_permission_transition(
                    actor, options["fingerprint"], changes
                )
            else:
                if options["fingerprint"] or options["changes_file"]:
                    raise CommandError("预览不接受变更参数；应用须显式 --apply")
                result = preview_quotation_permission_transition(actor)
        except (HttpError, PermissionDenied, OSError, ValueError) as error:
            raise CommandError(str(error) or "操作者无权执行授权收敛") from error
        self.stdout.write(json.dumps(result, ensure_ascii=False, indent=2))
