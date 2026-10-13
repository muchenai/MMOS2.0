from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor

from modules.integration.feishu.event_verifier import VerificationError
from modules.integration.services import check_approval_observation_config


class Command(BaseCommand):
    help = "飞书审批 SDK 长连接，仅观察留存；不开放 HTTP、不执行人事异动。"

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="只读配置与迁移预检，不联网")

    def handle(self, *args, **options):
        try:
            executor = MigrationExecutor(connection)
            if executor.migration_plan(executor.loader.graph.leaf_nodes()):
                raise CommandError("approval_migrations_required")
            row = check_approval_observation_config()
            # Import verifies the locked SDK exists but never creates an API client.
            import lark_oapi  # noqa: F401

            from modules.integration.feishu.approval_websocket import run_approval_listener

            self.stdout.write(f"feishu_ws_preflight_ok receive_only config={row.pk}")
            if not options["check"]:
                run_approval_listener()
        except VerificationError as error:
            raise CommandError(error.code) from None
        except DatabaseError:
            raise CommandError("approval_database_unavailable") from None
        except ImportError:
            raise CommandError("approval_sdk_required") from None
