"""Preview trial upload / startup repair work; no project or result mutations."""

import json

from django.core.management.base import BaseCommand

from modules.annotation.services import reconcile_trial_output_work


class Command(BaseCommand):
    help = "Preview trial output and startup repair tasks; use --apply after review."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        self.stdout.write(json.dumps(reconcile_trial_output_work(apply=options["apply"])))
