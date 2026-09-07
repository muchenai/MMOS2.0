from django.apps import AppConfig


class OrganizationConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.organization"
    verbose_name = "公司、部门、岗位等组织结构"
