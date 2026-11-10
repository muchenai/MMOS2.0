"""Apply an explicitly reviewed manifest; preview is the default."""

import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from modules.annotation.services import reconcile_customer_companies


class Command(BaseCommand):
    help = "Validate reviewed historical mappings; writes only with --apply."

    def add_arguments(self, parser):
        parser.add_argument("manifest")
        parser.add_argument("--actor", type=int, required=True)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        try:
            manifest = json.loads(Path(options["manifest"]).read_text(encoding="utf-8-sig"))
            result = reconcile_customer_companies(
                get_user_model().objects.get(pk=options["actor"]), manifest, apply=options["apply"]
            )
        except Exception as error:
            raise CommandError(type(error).__name__) from None
        self.stdout.write(json.dumps(result, ensure_ascii=False, indent=2))
        if any(item["status"] == "PENDING" for item in result["items"]):
            raise CommandError("Unresolved items remain; completed items were preserved.")
