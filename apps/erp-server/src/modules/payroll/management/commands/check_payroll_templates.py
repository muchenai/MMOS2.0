import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from modules.payroll import services


class Command(BaseCommand):
    help = "离线核验脱敏个税／公积金样板的实际格式和表头，不查询人员、不匹配金额、不入账。"
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("files", nargs="+", help="一个或多个脱敏 .xls/.xlsx 样板路径")

    def handle(self, *args, files, **options):
        if len(files) > services.STATUTORY_MAX_FILES:
            raise CommandError("一次选择的样板数量超过限制")
        reports = []
        total = 0
        for index, filename in enumerate(files, 1):
            path = Path(filename)
            try:
                if not path.is_file():
                    raise CommandError(f"第 {index} 份样板不是可读的普通文件")
                with path.open("rb") as stream:
                    content = stream.read(services.STATUTORY_MAX_FILE_BYTES + 1)
            except OSError:
                raise CommandError(f"无法读取第 {index} 份样板") from None
            total += len(content)
            if total > services.STATUTORY_MAX_BATCH_BYTES:
                raise CommandError("样板总大小超过限制")
            try:
                reports.append(
                    {"index": index, **services.inspect_statutory_template(path.name, content)}
                )
            except services.StatutoryTemplateError as exc:
                raise CommandError(f"第 {index} 份样板未通过格式核验：{exc}") from None
        return json.dumps({"mode": "FORMAT_ONLY", "files": reports}, ensure_ascii=False)
