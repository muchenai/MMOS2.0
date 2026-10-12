"""默认预检；--apply 显式授权原子写入。仅本地升级，不暴露 HTTP。"""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from modules.organization.services import apply_company_mapping


def unique_json_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON 存在重复字段")
        result[key] = value
    return result


class Command(BaseCommand):
    help = "验证完整公司 ID 清单；默认 dry-run，--apply 才写入。"

    def add_arguments(self, parser):
        parser.add_argument("--manifest", required=True)
        parser.add_argument("--inventory", required=True)
        parser.add_argument("--confirmed-by", required=True, type=int)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        try:
            inventory_bytes = Path(options["inventory"]).read_bytes()
            inventory = json.loads(inventory_bytes, object_pairs_hook=unique_json_pairs)
            manifest = json.loads(
                Path(options["manifest"]).read_bytes(), object_pairs_hook=unique_json_pairs
            )
            result = apply_company_mapping(
                options["confirmed_by"],
                manifest=manifest,
                inventory=inventory,
                inventory_bytes=inventory_bytes,
                apply=options["apply"],
            )
        except (OSError, ValueError) as error:
            # 不打印载荷/原始数据库异常，不暴露人员或凭证。
            raise CommandError(
                str(error) if isinstance(error, ValueError) else "无法读取清单或盘点文件"
            ) from error
        self.stdout.write(json.dumps(result, ensure_ascii=False, sort_keys=True))
