"""Preview first; explicitly close stale historical-feishu-output SOURCE_INACTIVE cases."""

import json

from django.core.management.base import BaseCommand

from modules.annotation.services import cleanup_historical_source_inactive_cases


class Command(BaseCommand):
    help = (
        "Preview or close open SOURCE_INACTIVE output cases generated solely from "
        "historical-feishu-output backfill rows. Dry-run by default; pass --apply to write."
    )

    def add_arguments(self, parser):
        parser.add_argument("--project-id", type=int)
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Persist cleanup changes. Without --apply this command is read-only.",
        )

    def handle(self, *args, **options):
        result = cleanup_historical_source_inactive_cases(
            project_id=options["project_id"],
            apply=options["apply"],
        )
        self.stdout.write(json.dumps(result, ensure_ascii=False))
