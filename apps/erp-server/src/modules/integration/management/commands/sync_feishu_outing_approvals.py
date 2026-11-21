from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from modules.integration.feishu.approval_client import ApprovalReadError
from modules.integration.services import sync_outing_approval_instances


class Command(BaseCommand):
    help = "Read official Feishu outing instances into the MMOS display projection."

    def add_arguments(self, parser):
        parser.add_argument("--hours", type=int, default=24)
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        hours = options["hours"]
        if not 1 <= hours <= 24 * 7:
            raise CommandError("hours must be between 1 and 168")
        try:
            end_time = timezone.now()
            result = sync_outing_approval_instances(
                start_time=end_time - timedelta(hours=hours),
                end_time=end_time,
                limit=options["limit"],
            )
        except (ApprovalReadError, ValueError) as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(self.style.SUCCESS(str(result)))
