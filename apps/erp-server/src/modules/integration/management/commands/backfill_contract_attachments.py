"""Explicit, audited archive backfill of existing contract projections."""

import json

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from modules.integration.services import backfill_contract_attachments


class Command(BaseCommand):
    help = "Archive existing contract attachments with a genuine authorized user"

    def add_arguments(self, parser):
        parser.add_argument("--source-id", type=int, required=True)
        parser.add_argument("--actor-id", type=int, required=True)
        parser.add_argument("--limit", type=int, default=1000)
        parser.add_argument("--after-id", type=int, default=0)
        parser.add_argument(
            "--execute",
            action="store_true",
            help="Process synchronously; interrupted work remains recoverable",
        )

    def handle(self, *args, **options):
        actor = get_user_model().objects.get(pk=options["actor_id"])
        result = backfill_contract_attachments(
            actor,
            source_id=options["source_id"],
            limit=options["limit"],
            after_id=options["after_id"],
            execute=options["execute"],
        )
        self.stdout.write(json.dumps(result))
