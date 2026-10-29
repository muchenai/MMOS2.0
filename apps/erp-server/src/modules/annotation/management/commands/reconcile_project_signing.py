"""Preview signing backfill and startup eligibility; application is explicit."""

import json

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from modules.annotation.services import reconcile_project_signing


class Command(BaseCommand):
    help = (
        "Preview signing tasks, evidence validity and eligible waiting projects; "
        "use --apply with an administrator."
    )

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--actor-id", type=int)
        parser.add_argument("--project-id", type=int)

    def handle(self, *args, **options):
        actor = None
        if options["apply"]:
            actor = (
                get_user_model()
                .objects.filter(pk=options["actor_id"], is_active=True, is_superuser=True)
                .first()
            )
            if not actor:
                raise CommandError("--apply requires --actor-id of an active system administrator")
        self.stdout.write(
            json.dumps(
                reconcile_project_signing(
                    actor=actor, apply=options["apply"], project_id=options["project_id"]
                ),
                ensure_ascii=False,
            )
        )
