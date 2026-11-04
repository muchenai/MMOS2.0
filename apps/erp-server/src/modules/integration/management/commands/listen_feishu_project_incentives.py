from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor

from modules.integration.feishu.event_verifier import VerificationError
from modules.integration.feishu.project_incentive_websocket import (
    check_observation_config,
    run_listener,
)


class Command(BaseCommand):
    help = "Project bot native approval listener; receive-only and disabled by default."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="Local preflight; no subscription")

    def handle(self, *args, **options):
        try:
            executor = MigrationExecutor(connection)
            if executor.migration_plan(executor.loader.graph.leaf_nodes()):
                raise CommandError("project_incentive_migrations_required")
            check_observation_config()
            self.stdout.write("project_incentive_preflight_ok receive_only")
            if not options["check"]:
                run_listener()
        except VerificationError as exc:
            raise CommandError(exc.code) from None
        except DatabaseError:
            raise CommandError("project_incentive_database_unavailable") from None
