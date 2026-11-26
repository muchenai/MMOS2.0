from django.core.management.base import BaseCommand, CommandError

from modules.integration.use_cases.fadada_chain_check import run_chain_check


class Command(BaseCommand):
    help = (
        "Walk the FASC v5.1 transport chain (token, upload, process, optional draft task) "
        "and report which step fails. Read-only unless --create-task is passed."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--template-id",
            default="",
            help="Also probe one sign template under FADADA_OPEN_CORP_ID.",
        )
        parser.add_argument(
            "--create-task",
            action="store_true",
            help="Create a draft sign task (autoStart=false). Nothing is sent to a signer.",
        )
        parser.add_argument("--actor-name", default="", help="Signer name for the draft task.")
        parser.add_argument("--actor-phone", default="", help="Optional mobile for the signer.")

    def handle(self, *args, **options):
        try:
            result = run_chain_check(
                create_task=options["create_task"],
                template_id=options["template_id"],
                actor_name=options["actor_name"],
                actor_phone=options["actor_phone"],
            )
        except ValueError as exc:
            raise CommandError(str(exc)) from None

        for step in result["steps"]:
            mark = "PASS" if step["ok"] else ("WARN" if not step["required"] else "FAIL")
            self.stdout.write(f"{mark} {step['name']:<12} {step['detail']}")

        if result["file_id"]:
            self.stdout.write(f"file_id={result['file_id']}")
        if result["task_id"]:
            self.stdout.write(f"signTaskId={result['task_id']} (draft, nothing was sent)")

        if not result["ok"]:
            raise CommandError("Fadada transport chain is not complete")
        self.stdout.write("chain=ok")
