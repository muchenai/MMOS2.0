"""Read-only historical company inventory. Explicit sources are optional."""

import json

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from modules.annotation.services import customer_company_preflight


class Command(BaseCommand):
    help = "Export nonsensitive historical source IDs/digests; never writes business data."

    def add_arguments(self, parser):
        parser.add_argument("--actor", type=int, required=True)
        parser.add_argument("--sources", help="JSON file containing [{model, id}]")

    def handle(self, *args, **options):
        from pathlib import Path

        try:
            sources = (
                json.loads(Path(options["sources"]).read_text(encoding="utf-8-sig"))
                if options["sources"]
                else None
            )
            result = customer_company_preflight(
                get_user_model().objects.get(pk=options["actor"]), sources=sources
            )
        except Exception as error:
            raise CommandError(type(error).__name__) from None
        self.stdout.write(json.dumps(result, ensure_ascii=False, indent=2))
