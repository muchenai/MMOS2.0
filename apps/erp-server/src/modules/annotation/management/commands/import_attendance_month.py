"""Explicit, actor-authorized copies; dry-run unless --apply is present."""

import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.management.base import BaseCommand, CommandError
from ninja.errors import HttpError

from modules.annotation import services


class Command(BaseCommand):
    help = (
        "Validate explicit legacy attendance assignments; only --apply writes new cutover copies."
    )

    def add_arguments(self, parser):
        parser.add_argument("--mapping", required=True, help="JSON array of explicit assignments.")
        parser.add_argument("--actor-id", required=True, type=int)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        actor = get_user_model().objects.filter(pk=options["actor_id"]).first()
        if actor is None:
            raise CommandError("active_real_actor_required")
        try:
            assignments = json.loads(Path(options["mapping"]).read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, ValueError):
            raise CommandError("invalid_attendance_mapping_file") from None
        try:
            result = services.import_attendance_month_legacy(
                actor, assignments, dry_run=not options["apply"]
            )
        except PermissionDenied:
            raise CommandError("manage_attendance_scope_all_required") from None
        except HttpError as error:
            raise CommandError(str(error)) from None
        self.stdout.write(json.dumps(result, ensure_ascii=False))
