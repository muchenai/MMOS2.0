import json

from django.core.management.base import BaseCommand

from modules.annotation.services import project_v1_preflight


class Command(BaseCommand):
    help = "只读检查项目 V1 回填缺口；输出计数和 ID，不输出历史 JSON 或人员内容"

    def handle(self, *args, **options):
        self.stdout.write(json.dumps(project_v1_preflight(), ensure_ascii=False))
