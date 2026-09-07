from django.apps import AppConfig


class PayrollConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.payroll"
    verbose_name = "薪资计算、复核和结果"
