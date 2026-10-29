import json

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from ninja.errors import HttpError

from modules.iam.models import User
from modules.integration.feishu.event_verifier import VerificationError
from modules.integration.services import initialize_finance_approval_config


class Command(BaseCommand):
    help = "Preview finance source configuration from verified login evidence; --apply persists it."

    def add_arguments(self, parser):
        parser.add_argument("--confirmed-by", type=int, required=True)
        parser.add_argument("--login-user-id", type=int, required=True)
        parser.add_argument("--company-id", type=int)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        try:
            if options["apply"]:
                executor = MigrationExecutor(connection)
                if executor.migration_plan(executor.loader.graph.leaf_nodes()):
                    raise CommandError("finance_approval_migrations_required")
            result = initialize_finance_approval_config(
                User.objects.filter(pk=options["confirmed_by"]).first(),
                login_user_id=options["login_user_id"],
                company_id=options["company_id"],
                apply=options["apply"],
            )
        except PermissionDenied:
            raise CommandError("finance_approval_configuration_forbidden") from None
        except HttpError as error:
            raise CommandError(error.message) from None
        except VerificationError as error:
            raise CommandError(error.code) from None
        except ValidationError:
            raise CommandError("finance_approval_configuration_invalid") from None
        except DatabaseError:
            raise CommandError("finance_approval_database_unavailable") from None
        self.stdout.write(json.dumps(result, sort_keys=True))
