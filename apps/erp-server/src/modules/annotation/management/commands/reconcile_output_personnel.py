"""Preview first; explicitly apply historical output participation through services."""

import json

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.management.base import BaseCommand, CommandError

from modules.annotation.models import ProjectOutputFact
from modules.annotation.services import reconcile_output_personnel


class Command(BaseCommand):
    help = "Preview historical output personnel; --apply writes associations with an audit actor."

    def add_arguments(self, parser):
        parser.add_argument("--actor-id", type=int, required=True)
        parser.add_argument("--project-id", type=int)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        actor = (
            get_user_model()
            .objects.filter(pk=options["actor_id"], is_active=True, is_integration_principal=False)
            .first()
        )
        if actor is None:
            raise CommandError("An active real user is required")
        if options["project_id"] is None and not actor.is_superuser:
            raise CommandError("All-project reconciliation requires a system administrator")
        projects = (
            [options["project_id"]]
            if options["project_id"] is not None
            else ProjectOutputFact.objects.order_by("project_id")
            .values_list("project_id", flat=True)
            .distinct()
        )
        results = []
        try:
            for project_id in projects:
                results.append(
                    reconcile_output_personnel(
                        actor=actor, project_id=project_id, apply=options["apply"]
                    )
                )
        except PermissionDenied as error:
            raise CommandError(
                "Project visibility and output sync permission are required"
            ) from error
        self.stdout.write(
            json.dumps(
                {
                    "applied": options["apply"],
                    "projects": results,
                    "totals": {
                        key: sum(r[key] for r in results)
                        for key in ("created", "updated", "unchanged", "skipped")
                    },
                },
                ensure_ascii=False,
            )
        )
