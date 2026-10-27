"""Explicit-file administrative import; preview is the default."""

from pathlib import Path

from django.core.exceptions import PermissionDenied
from django.core.management.base import BaseCommand, CommandError

from modules.iam.models import User
from modules.payroll.services import import_position_cost_csv


class Command(BaseCommand):
    help = "Preview position cost versions; --apply requires an authorized --actor-id"

    def add_arguments(self, parser):
        parser.add_argument("file")
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--actor-id", type=int)

    def handle(self, *args, **options):
        if options["actor_id"] is None:
            raise CommandError("An authorized --actor-id is required")
        actor = User.objects.filter(pk=options["actor_id"]).first()
        try:
            content = Path(options["file"]).read_text(encoding="utf-8-sig")
            result = import_position_cost_csv(
                actor=actor,
                content=content,
                apply=options["apply"],
                source_reference=Path(options["file"]).name,
            )
        except (OSError, UnicodeError, ValueError, PermissionDenied) as exc:
            raise CommandError("Position cost import rejected") from exc
        self.stdout.write(
            f"preview={result.preview} created={result.created_count} "
            f"unchanged={result.unchanged_count}"
        )
