"""Safe read-only inventory through the annotation service boundary."""

import json

from django.core.management.base import BaseCommand

from modules.annotation import services


class Command(BaseCommand):
    help = "Read-only attendance month cutover inventory; never assigns owners or writes data."

    def add_arguments(self, parser):
        parser.add_argument("--json", action="store_true", help="Emit JSON (the default output).")

    def handle(self, *args, **options):
        report = services.preflight_attendance_month_legacy()
        self.stdout.write(json.dumps(report, ensure_ascii=False, default=str))
