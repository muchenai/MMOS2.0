from django.apps import AppConfig


class IntegrationConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.integration"
    verbose_name = "飞书、对象存储和外部系统适配"
