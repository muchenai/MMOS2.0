import json
import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from modules.iam.checks import AUTHENTICATION, READ_SCOPE, read_scope_configured


class Command(BaseCommand):
    help = "从显式配置 MIDDLEWARE 的 backend.json 生成仅修正权限复用的部署副本。"

    def add_arguments(self, parser):
        parser.add_argument("source", type=Path)
        parser.add_argument("output", type=Path)

    def handle(self, *args, source, output, **options):
        try:
            config = json.loads(source.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as error:
            raise CommandError("无法读取源 JSON 配置。") from error
        chain = config.get("MIDDLEWARE") if isinstance(config, dict) else None
        if (
            not isinstance(chain, list)
            or not all(isinstance(item, str) for item in chain)
            or AUTHENTICATION not in chain
        ):
            raise CommandError("源配置须包含带 Django 身份认证中间件的 MIDDLEWARE 列表。")
        if not read_scope_configured(chain):
            config["MIDDLEWARE"] = [item for item in chain if item != READ_SCOPE] + [READ_SCOPE]
        # Production snapshots can contain credentials. Create a private new file;
        # never truncate an existing snapshot or print its contents.
        payload = json.dumps(config, ensure_ascii=False, indent=2) + "\n"
        try:
            fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except OSError as error:
            raise CommandError("无法创建部署副本，请指定不存在的输出文件。") from error
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(payload)
        except OSError as error:
            output.unlink(missing_ok=True)
            raise CommandError("部署副本写入失败。") from error
        self.stdout.write("已生成权限复用配置副本。")
