"""Preview is safe by default; apply requires a current preview digest."""

from django.core.exceptions import PermissionDenied
from django.core.management.base import BaseCommand, CommandError

from modules.iam.models import User
from modules.payroll.services import apply_position_cost_mapping, preview_position_cost_mapping


class Command(BaseCommand):
    help = "Preview exact position mapping; apply requires --actor-id and --preview-digest"

    def add_arguments(self, parser):
        parser.add_argument("--actor-id", type=int, required=True)
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--preview-digest")

    def handle(self, *args, **options):
        actor = User.objects.filter(pk=options["actor_id"]).first()
        try:
            if options["apply"]:
                if not options["preview_digest"]:
                    raise ValueError("Preview digest required")
                result = apply_position_cost_mapping(
                    actor=actor, preview_digest=options["preview_digest"]
                )
                self.stdout.write(
                    f"preview=False mapped={result['mapped_count']} "
                    f"anomalies={result['anomaly_count']} digest={result['digest']}"
                )
            else:
                result = preview_position_cost_mapping(actor=actor)
                self.stdout.write(
                    f"preview=True mapped={len(result['mappings'])} "
                    f"anomalies={len(result['anomalies'])} digest={result['digest']}"
                )
                for item in result["mappings"]:
                    self.stdout.write(f"row_id={item['row_id']} position_id={item['position_id']}")
                for item in result["anomalies"]:
                    self.stdout.write(
                        f"row_id={item['row_id']} reason={item['reason']} "
                        f"candidate_ids={item['candidate_ids']}"
                    )
        except (ValueError, PermissionDenied) as exc:
            raise CommandError(
                "Position cost mapping rejected; preview again with an authorized actor"
            ) from exc
