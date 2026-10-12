"""本机操作员使用的只读盘点入口，不通过 HTTP 暴露。"""

import json
from hashlib import sha256
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from modules.organization.services import audit_organization_model


class Command(BaseCommand):
    help = "只读盘点组织、任职、权限依赖和实际迁移状态；不回填数据。"
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--output", required=True, help="新的本地 JSON 文件，不覆盖已有文件")

    def handle(self, *args, **options):
        output = Path(options["output"]).resolve()
        if output.exists():
            raise CommandError("报告文件已存在，请使用新路径以保留原始证据。")
        try:
            report = audit_organization_model()
        except ValueError as error:
            raise CommandError(str(error)) from error
        content = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(content)
        except FileExistsError as error:
            raise CommandError("报告文件已存在，请使用新路径。") from error
        except OSError as error:
            raise CommandError("无法写入盘点文件，请检查目录权限及磁盘空间。") from error
        self.stdout.write(f"只读盘点已输出：{output}")
        self.stdout.write(f"SHA-256：{sha256(content.encode('utf-8')).hexdigest()}")
        self.stdout.write(f"采集状态：{report['collection_status']}；公司归属仍须人工确认。")
