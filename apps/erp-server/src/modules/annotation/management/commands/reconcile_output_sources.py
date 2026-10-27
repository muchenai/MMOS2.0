"""Report historical binding conflicts without changing data or reading Feishu."""

import json

from django.core.management.base import BaseCommand

from modules.annotation.services import reconcile_output_sources


class Command(BaseCommand):
    help = "Read-only output binding reconciliation; no automatic backfill or overwrite."

    def handle(self, *args, **options):
        self.stdout.write(json.dumps(reconcile_output_sources(), ensure_ascii=False))
