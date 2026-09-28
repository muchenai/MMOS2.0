from django.core.management.base import BaseCommand

from modules.iam.services import initialize_hr_roles


class Command(BaseCommand):
    help = "幂等初始化 ERP 人事管理员权限组，不自动分配用户"

    def handle(self, *args, **options):
        for name in initialize_hr_roles():
            self.stdout.write(name)
