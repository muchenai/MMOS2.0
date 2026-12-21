from django.core.management.base import BaseCommand

from modules.approval.services import reconcile_approval_progress


class Command(BaseCommand):
    help = "按历史任务的分派版本核对候选人及分派部门快照，默认仅预检。"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="仅补录已有明确分派证据的空快照")

    def handle(self, *args, **options):
        result = reconcile_approval_progress(apply=options["apply"])
        self.stdout.write(
            f"可补录 {result['eligible']}，无证据 {result['unverified']}，"
            f"实际补录 {result['updated']}"
        )
