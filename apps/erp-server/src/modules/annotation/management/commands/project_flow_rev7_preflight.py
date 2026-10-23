"""Operator-only read-only inventory before a revision7 rollout."""

import json

from django.core.management.base import BaseCommand

from modules.annotation.services import project_flow_rev7_preflight


class Command(BaseCommand):
    help = "Read-only revision7 inventory: IDs and evidence classifications; never migrates data."

    def handle(self, *args, **options):
        self.stdout.write(
            json.dumps(
                project_flow_rev7_preflight(),
                ensure_ascii=False,
                sort_keys=True,
                indent=2,
            )
        )
