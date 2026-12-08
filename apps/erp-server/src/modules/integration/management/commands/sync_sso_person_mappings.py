import json

from django.core.management.base import BaseCommand

from modules.integration.services import backfill_person_mappings_from_sso


class Command(BaseCommand):
    help = "预览或回填与飞书 SSO 登录同应用的 FeishuPersonMapping；默认只读预演，加 --apply 落库。"

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply",
            action="store_true",
            help="写入缺失的同应用 FeishuPersonMapping；默认仅只读预演。",
        )

    def handle(self, *args, **options):
        summary = backfill_person_mappings_from_sso(apply=bool(options["apply"]))
        self.stdout.write(json.dumps(summary, ensure_ascii=False))
