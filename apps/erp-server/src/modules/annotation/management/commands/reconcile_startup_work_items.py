"""Preview missing startup work; --apply explicitly reconciles domain work only."""

import json

from django.core.management.base import BaseCommand

from modules.annotation.services import reconcile_startup_work_items


class Command(BaseCommand):
    help = "Preview startup work reconciliation; --apply persists missing work and ownership."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        self.stdout.write(json.dumps(reconcile_startup_work_items(apply=options["apply"])))
