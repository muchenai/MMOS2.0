from django.core.management.base import BaseCommand, CommandError

from modules.integration import services


class Command(BaseCommand):
    help = "Read and preview the configured Feishu candidate view without writing any records."

    def handle(self, *args, **options):
        try:
            result = services.check_onboarding_candidate_source()
        except ValueError as exc:
            raise CommandError(str(exc)) from None
        if result["state"] != "validated":
            raise CommandError(result["state"])
        self.stdout.write(" ".join(f"{key}={value}" for key, value in result.items()))
