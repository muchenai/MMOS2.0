from django.core.management.base import BaseCommand

from modules.integration.services import queue_approval_display_reads
from modules.integration.use_cases.approval_display_metadata import refresh_empty_approval_forms


class Command(BaseCommand):
    help = "Queue at most 100 accepted approval instances for independent safe metadata reads."

    def add_arguments(self, parser):
        parser.add_argument(
            "--refresh-empty-forms",
            action="store_true",
            help="Synchronously backfill READ projections that still have empty form fields.",
        )

    def handle(self, *args, **options):
        queued = queue_approval_display_reads()
        self.stdout.write(f"Queued: {queued}")
        if options.get("refresh_empty_forms"):
            refreshed = refresh_empty_approval_forms()
            self.stdout.write(f"Refreshed empty forms: {refreshed}")
