"""离线公司初始化；默认只预检，不供 HTTP/同步 Worker 使用。"""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from modules.organization.services import initialize_company_upgrade

from .apply_company_mapping import unique_json_pairs


class Command(BaseCommand):
    help = "预检唯一公司初始化与明确顶层部门挂接；--apply 才写入，不切换权限模式。"

    def add_arguments(self, parser):
        parser.add_argument("--manifest", required=True)
        parser.add_argument("--inventory", required=True)
        parser.add_argument("--confirmed-by", required=True, type=int)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        try:
            inventory_bytes = Path(options["inventory"]).read_bytes()
            result = initialize_company_upgrade(
                options["confirmed_by"],
                manifest=json.loads(
                    Path(options["manifest"]).read_bytes(), object_pairs_hook=unique_json_pairs
                ),
                inventory=json.loads(inventory_bytes, object_pairs_hook=unique_json_pairs),
                inventory_bytes=inventory_bytes,
                apply=options["apply"],
            )
        except (OSError, ValueError) as error:
            raise CommandError(
                "无法读取或解析升级清单"
                if isinstance(error, (OSError, json.JSONDecodeError))
                else str(error)
            ) from error
        self.stdout.write(json.dumps(result, ensure_ascii=False, sort_keys=True))
