import json

from django.core.management.base import BaseCommand
from django.db import connection, transaction

from modules.integration.services import reconcile_login_mappings


class Command(BaseCommand):
    help = (
        "只读核对登录应用的飞书登录绑定与人员映射是否一致；只输出计数和内部人员 ID。"
        "每条映射约 7 次只读查询，数千条时需数十秒。"
    )

    def add_arguments(self, parser):
        parser.add_argument("--sample-limit", type=int, default=20)

    def handle(self, *args, **options):
        outermost = not connection.in_atomic_block
        with transaction.atomic():
            if outermost and connection.vendor == "postgresql":
                # One snapshot for both passes; any accidental write fails.
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            result = reconcile_login_mappings(sample_limit=max(0, options["sample_limit"]))
        self.stdout.write(json.dumps(result, ensure_ascii=False, sort_keys=True))
