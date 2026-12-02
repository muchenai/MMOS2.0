from django.core.management.base import BaseCommand, CommandError

from modules.integration import services


class Command(BaseCommand):
    help = "Preview or queue archival for snapshots verified against the current Feishu source."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--after-id", type=int, default=0)
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *, apply, after_id, limit, **options):
        if after_id < 0 or not 1 <= limit <= 1000:
            raise CommandError("after-id must be >= 0; limit must be between 1 and 1000")
        try:
            result = services.backfill_personnel_attachment_archives(
                after_id=after_id, limit=limit, apply=apply
            )
        except ValueError as exc:
            raise CommandError(str(exc)) from None
        summary = f"matched={result['matched']} after_id={result['after_id']}"
        self.stdout.write(f"apply={apply} {summary}")
