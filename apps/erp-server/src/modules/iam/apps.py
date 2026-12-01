from django.apps import AppConfig


class IamConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.iam"
    verbose_name = "身份、会话、飞书 SSO 与授权"

    def ready(self):
        from . import checks  # noqa: F401 — register deployment checks
