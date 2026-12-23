from django.core.management.base import BaseCommand, CommandError

from modules.integration import services


class Command(BaseCommand):
    help = "Read and validate the configured Feishu personnel master view without writing records."

    def handle(self, *args, **options):
        try:
            result = services.check_personnel_source()
        except ValueError as exc:
            problems = getattr(exc, "problems", ())
            detail = "：" + "；".join(problems) if problems else ""
            raise CommandError(f"{exc}{detail}") from None
        if result["state"] != "validated":
            raise CommandError(result["state"])
        self.stdout.write(" ".join(f"{key}={value}" for key, value in result.items()))
