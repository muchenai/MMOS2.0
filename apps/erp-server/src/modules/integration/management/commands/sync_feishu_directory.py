from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "旧通讯录直写入口已停用；请在人事页面生成预览并确认首次导入"

    def handle(self, *args, **options):
        tenants = settings.FEISHU_ALLOWED_TENANT_KEYS
        if len(tenants) != 1:
            raise CommandError("需要且只允许配置一个飞书租户后才能写入人员主库。")
        raise CommandError("直写同步已停用，请在人事页面生成预览并由人事管理员确认。")
