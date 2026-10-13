from django.core.management.base import BaseCommand

from modules.integration.services import queue_approval_display_reads


class Command(BaseCommand):
    help = "Queue at most 100 accepted approval instances for independent safe metadata reads."

    def handle(self, *args, **options):
        self.stdout.write(f"Queued: {queue_approval_display_reads()}")
