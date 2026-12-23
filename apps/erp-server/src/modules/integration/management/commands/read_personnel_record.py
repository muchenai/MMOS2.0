from django.core.management.base import BaseCommand, CommandError

from modules.integration import services


class Command(BaseCommand):
    help = "Read one configured Feishu personnel record by employee number without writing records."

    def add_arguments(self, parser):
        parser.add_argument("employee_no")

    def handle(self, *args, **options):
        try:
            result = services.read_personnel_record(options["employee_no"])
        except ValueError as exc:
            problems = getattr(exc, "problems", ())
            detail = "：" + "；".join(problems) if problems else ""
            raise CommandError(f"{exc}{detail}") from None
        self.stdout.write(
            f"state=validated source_record_id={result['source_record_id']} "
            f"mapped_fields={result['mapped_fields']} returned_fields={len(result['fields'])}"
        )
