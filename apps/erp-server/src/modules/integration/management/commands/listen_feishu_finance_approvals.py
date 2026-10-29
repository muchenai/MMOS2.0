from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor

from modules.integration.feishu.event_verifier import VerificationError
from modules.integration.services import (
    check_finance_approval_observation_config,
    check_finance_approval_readiness,
)


class Command(BaseCommand):
    help = "Finance bot native approval SDK listener; receive-only, disabled by default."

    def add_arguments(self, parser):
        parser.add_argument(
            "--check", action="store_true", help="Read-only preflight; no connection"
        )

    def handle(self, *args, **options):
        try:
            check_finance_approval_observation_config(require_enabled=not options["check"])
            executor = MigrationExecutor(connection)
            if executor.migration_plan(executor.loader.graph.leaf_nodes()):
                raise CommandError("finance_approval_migrations_required")
            status = check_finance_approval_readiness()
            import lark_oapi  # noqa: F401

            from modules.integration.feishu.finance_approval_websocket import (
                run_finance_approval_listener,
            )

            self.stdout.write(
                "feishu_finance_ws_preflight_ok receive_only "
                f"definitions={status['definitions']} config={status['config_id']} "
                f"listener_enabled={str(status['listener_enabled']).lower()} "
                "external_subscription_verified=false"
            )
            if not options["check"]:
                run_finance_approval_listener()
        except VerificationError as error:
            raise CommandError(error.code) from None
        except DatabaseError:
            raise CommandError("finance_approval_database_unavailable") from None
        except ImportError:
            raise CommandError("finance_approval_sdk_required") from None
