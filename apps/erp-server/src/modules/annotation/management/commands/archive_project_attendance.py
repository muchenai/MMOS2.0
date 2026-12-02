"""Compatibility release only. Publish or recheck the sealed legacy attendance archive."""

import json

from django.core.management.base import BaseCommand, CommandError
from django.db import DEFAULT_DB_ALIAS, connections, transaction
from django.db.migrations.executor import MigrationExecutor

from modules.annotation.migrations._attendance_retirement import BASE_TARGETS, RetirementSnapshot
from modules.annotation.migrations._attendance_retirement_archive import (
    RetirementError,
    checked_archive,
)


class Command(BaseCommand):
    help = "Archive all retired project attendance and verify PM-month import receipts."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--database", default=DEFAULT_DB_ALIAS)
        parser.add_argument(
            "--list-blockers", action="store_true", help="List open record IDs and statuses."
        )
        parser.add_argument("--archive", help="Absolute path on the archive volume.")
        parser.add_argument(
            "--key-file", help="Absolute path to a separately protected Fernet key."
        )

    def handle(self, *args, **options):
        alias = options["database"]
        connection = connections[alias]
        loader = MigrationExecutor(connection).loader
        if (
            not set(BASE_TARGETS).issubset(loader.applied_migrations)
            or ("annotation", "0164_retire_project_attendance") in loader.applied_migrations
        ):
            raise CommandError("attendance_compatibility_schema_required")
        snapshot = RetirementSnapshot(loader.project_state(BASE_TARGETS).apps, connection)
        try:
            with transaction.atomic(using=alias):
                snapshot.lock()
                if options["list_blockers"]:
                    self.stdout.write(
                        json.dumps(
                            {
                                kind: list(rows.order_by("pk"))
                                for kind, rows in snapshot.open_items().items()
                            }
                        )
                    )
                    return
                snapshot.require_settled()
                counts = checked_archive(
                    options["archive"], options["key_file"], snapshot.sections, create=True
                )
        except RetirementError as error:
            raise CommandError(str(error)) from None
        self.stdout.write(json.dumps({"verified": True, "counts": counts}, sort_keys=True))
