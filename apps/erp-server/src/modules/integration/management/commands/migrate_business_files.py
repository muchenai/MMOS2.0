"""Administrator-only staged file inventory and copy tooling."""

import json

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.management.base import BaseCommand, CommandError

from modules.integration import services

SAFE_CODES = {
    "file_migration_id_invalid",
    "file_migration_limit_invalid",
    "file_migration_item_invalid",
    "file_migration_inventory_incomplete",
    "file_migration_outer_transaction",
    "file_storage_profile_changed",
    "source_profile_changed",
    "file_storage_config_invalid",
    "file_storage_credentials_missing",
    "source_unsafe",
    "source_missing",
}


class Command(BaseCommand):
    help = "Inventory, register verified local locations, or resume verified TOS copies."

    def add_arguments(self, parser):
        commands = parser.add_subparsers(dest="stage", required=True)
        for stage in ("inventory", "register-local", "run", "status"):
            command = commands.add_parser(stage)
            command.add_argument("--actor", type=int, required=True)
            if stage != "inventory":
                command.add_argument("--batch", required=True)
            if stage == "run":
                command.add_argument("--limit", type=int, default=100)
                command.add_argument("--item")

    def handle(self, *args, **options):
        try:
            actor = get_user_model().objects.filter(pk=options["actor"]).first()
            stage = options["stage"]
            if stage == "inventory":
                result = services.create_file_migration_inventory(actor)
            elif stage == "register-local":
                result = services.register_local_file_locations(actor, options["batch"])
            elif stage == "run":
                result = services.run_file_migration(
                    actor, options["batch"], limit=options["limit"], item_id=options["item"]
                )
            else:
                result = services.file_migration_status(actor, options["batch"])
        except PermissionDenied:
            raise CommandError("file_migration_permission_denied") from None
        except Exception as error:
            # Providers and configuration loaders can include credentials in errors.
            code = (
                str(error)
                if isinstance(error, ValueError) and str(error) in SAFE_CODES
                else "file_migration_command_failed"
            )
            raise CommandError(code) from None
        self.stdout.write(json.dumps(result, ensure_ascii=False))
