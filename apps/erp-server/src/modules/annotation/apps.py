from django.apps import AppConfig


class AnnotationConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.annotation"
    verbose_name = "标注类型项目管理"

    def ready(self):
        from .operating_signals import connect

        connect()
