from datetime import datetime

from django.core.management.base import BaseCommand, CommandError

from modules.integration.services import request_attendance_approval_history


class Command(BaseCommand):
    help = "Queue a resumable all-status history read for Feishu leave and overtime."

    def add_arguments(self, parser):
        parser.add_argument("--from", dest="start_at", required=True)
        parser.add_argument("--through", dest="through_at", required=True)
        parser.add_argument("--request-key", required=True)

    def handle(self, *args, **options):
        try:
            ids = request_attendance_approval_history(
                start_at=datetime.fromisoformat(options["start_at"]),
                through_at=datetime.fromisoformat(options["through_at"]),
                request_key=options["request_key"],
            )
        except ValueError as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(f"Queued attendance approval history jobs {ids}")
