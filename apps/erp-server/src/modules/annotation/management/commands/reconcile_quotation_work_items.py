"""Preview pending quotation work items for rev7 WAITING_QUOTE projects; no status mutations."""

import json

from django.core.management.base import BaseCommand

from modules.annotation.services import reconcile_quotation_work_items


class Command(BaseCommand):
    help = "Preview or apply quotation work item reconciliation; use --apply after review."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        self.stdout.write(json.dumps(reconcile_quotation_work_items(apply=options["apply"])))
