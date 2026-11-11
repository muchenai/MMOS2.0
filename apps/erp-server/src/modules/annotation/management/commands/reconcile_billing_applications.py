import json

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from modules.annotation.services import reconcile_billing_applications


class Command(BaseCommand):
    help = "Preview legacy unissued groups/singles; --apply requires an authorized PMO actor."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--actor-id", type=int)

    def handle(self, *args, **options):
        actor = None
        if options["apply"]:
            actor = get_user_model().objects.filter(pk=options["actor_id"], is_active=True).first()
            if actor is None:
                raise CommandError("--apply requires --actor-id for an active authorized PMO user")
        report = reconcile_billing_applications(actor, apply=options["apply"])
        self.stdout.write(json.dumps(report, ensure_ascii=False))
