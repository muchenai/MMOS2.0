from django.core.management.base import BaseCommand

from modules.iam.services import initialize_project_roles


class Command(BaseCommand):
    help = "幂等初始化项目 PMO/PM/资料管理员组；不自动分配任何用户"

    def handle(self, *args, **options):
        for name in initialize_project_roles():
            self.stdout.write(name)
