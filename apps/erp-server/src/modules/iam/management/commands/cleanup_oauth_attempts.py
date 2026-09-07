from django.core.management.base import BaseCommand
from django.utils import timezone

from modules.iam.models import OAuthAttempt


class Command(BaseCommand):
    help = "清理过期 OAuth 临时挑战，不影响登录审计和人员授权。"

    def handle(self, *args, **options):
        count, _ = OAuthAttempt.objects.filter(expires_at__lt=timezone.now()).delete()
        self.stdout.write(f"已清理 {count} 条过期挑战。")
