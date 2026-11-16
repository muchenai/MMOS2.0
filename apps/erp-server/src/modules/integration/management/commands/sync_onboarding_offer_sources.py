from django.core.management.base import BaseCommand, CommandError

from modules.integration import services


class Command(BaseCommand):
    help = "Synchronize the configured Feishu recruiting Offer view."

    def add_arguments(self, parser):
        parser.add_argument("--check-only", action="store_true")

    def handle(self, *args, **options):
        try:
            result = services.sync_onboarding_offer_sources(check_only=options["check_only"])
        except ValueError as exc:
            raise CommandError(str(exc)) from None
        if result["state"] in {"unconfigured", "busy"}:
            raise CommandError(result["state"])
        self.stdout.write(" ".join(f"{key}={value}" for key, value in result.items()))
