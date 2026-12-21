"""Compare old projects to their original initiation and trial evidence."""

import json

from django.core.management.base import BaseCommand

from modules.annotation.services import reconcile_initiation_paths


class Command(BaseCommand):
    help = "核对统一立项前的项目流程。默认只读，--apply 仅补齐证据明确的旧流程。"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        self.stdout.write(
            json.dumps(reconcile_initiation_paths(apply=options["apply"]), ensure_ascii=False)
        )
