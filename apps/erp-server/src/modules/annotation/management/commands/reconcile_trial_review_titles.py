"""Preview historical trial todo titles; apply explicitly after reviewing the preview."""

import json

from django.core.management.base import BaseCommand

from modules.annotation.services import reconcile_trial_review_titles


class Command(BaseCommand):
    help = "Preview trial todo title corrections; --apply changes titles only, not workflow state."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        self.stdout.write(json.dumps(reconcile_trial_review_titles(apply=options["apply"])))
