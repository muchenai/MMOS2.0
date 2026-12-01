import json

from django.core.management.base import BaseCommand

from modules.iam.services import bank_import_journal_gaps


class Command(BaseCommand):
    help = "只读列出有银行流水导入类权限、但缺少查看财务日记账权限的角色绑定、人员例外和旧权限组"

    def handle(self, *args, **options):
        self.stdout.write(json.dumps(bank_import_journal_gaps(), ensure_ascii=False, indent=2))
