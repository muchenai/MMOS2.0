import json
from pathlib import Path

from django.core.exceptions import PermissionDenied
from django.core.management.base import BaseCommand, CommandError
from ninja.errors import HttpError

from modules.iam.models import User
from modules.iam.services import apply_permission_conversion, preview_permission_conversion


class Command(BaseCommand):
    help = "Preview equivalent permission conversion, or explicitly apply a reviewed preview."

    def add_arguments(self, parser):
        parser.add_argument("--actor-id", type=int, required=True)
        action = parser.add_mutually_exclusive_group(required=True)
        action.add_argument("--preview", action="store_true")
        action.add_argument("--apply", action="store_true")
        parser.add_argument("--output")
        parser.add_argument("--preview-token")
        parser.add_argument("--reason")

    def handle(self, *args, **options):
        actor = User.objects.filter(pk=options["actor_id"]).first()
        try:
            if options["preview"]:
                if not options["output"]:
                    raise CommandError("--preview requires --output outside the repository")
                output = Path(options["output"]).resolve()
                if any((parent / ".git").exists() for parent in output.parents):
                    raise CommandError("Preview credentials must be saved outside the repository")
                report = preview_permission_conversion(actor)
                # Exclusive creation protects a prior reviewed report from accidental overwrite.
                with output.open("x", encoding="utf-8") as stream:
                    json.dump(report, stream, ensure_ascii=False, indent=2)
                self.stdout.write(f"Preview saved to {output}; no cutover applied")
                return
            if not options["preview_token"] or not options["reason"]:
                raise CommandError("--apply requires --preview-token and --reason")
            result = apply_permission_conversion(
                actor, preview_token=options["preview_token"], reason=options["reason"]
            )
            self.stdout.write(json.dumps(result))
        except PermissionDenied:
            raise CommandError("An active superuser is required") from None
        except HttpError as exc:
            raise CommandError(exc.message) from None
        except OSError as exc:
            raise CommandError(f"Cannot save preview: {exc.strerror}") from None
