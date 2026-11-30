import json
from hashlib import sha256
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from modules.hr import services


class Command(BaseCommand):
    help = "Preview or initialize MCE reservations from a verified complete inventory"

    def add_arguments(self, parser):
        parser.add_argument("inventory", type=Path)
        parser.add_argument("--reference", required=True)
        parser.add_argument("--apply", action="store_true")
        parser.add_argument(
            "--reserve-occupancy",
            action="store_true",
            help=(
                "Use a sources object with personnel, onboarding, departed and training_exits "
                "groups. "
                "Each group lists snapshots with reference, complete and numbers fields."
            ),
        )

    def handle(self, *, inventory, reference, apply, reserve_occupancy, **options):
        try:
            content = inventory.read_bytes()
            entries = json.loads(content)
            result = services.initialize_candidate_numbers(
                entries=entries,
                reference=reference,
                digest=sha256(content).hexdigest(),
                apply=apply,
                reserve_occupancy=reserve_occupancy,
            )
        except (OSError, ValueError) as exc:
            raise CommandError(
                "MCE inventory rejected. Check its format or existing initialization."
            ) from exc
        if result["state"] == "blocked":
            raise CommandError(json.dumps(result))
        self.stdout.write(json.dumps(result))
