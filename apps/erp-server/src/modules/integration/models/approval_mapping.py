"""审批选项不是通讯录 ID；管理员显式维护两者与 ERP 目标的关系。"""

from django.conf import settings
from django.db import models


class ApprovalTargetMapping(models.Model):
    config = models.ForeignKey("integration.FeishuSyncConfig", on_delete=models.PROTECT)
    approval_code = models.CharField(max_length=128)
    widget_id = models.CharField(max_length=128)
    external_value = models.CharField(max_length=256)
    kind = models.CharField(
        max_length=16,
        choices=[("DEPARTMENT", "部门"), ("POSITION", "职位"), ("WORK_LOCATION", "工作地点")],
    )
    department = models.ForeignKey(
        "organization.Organization", null=True, blank=True, on_delete=models.PROTECT
    )
    position = models.ForeignKey(
        "organization.Position", null=True, blank=True, on_delete=models.PROTECT
    )
    work_location = models.ForeignKey(
        "organization.WorkLocation", null=True, blank=True, on_delete=models.PROTECT
    )
    version = models.PositiveIntegerField(default=1)
    is_active = models.BooleanField(default=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "feishu_approval_target_mapping"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["config", "approval_code", "widget_id", "external_value"],
                name="approval_target_mapping_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    kind="DEPARTMENT",
                    department__isnull=False,
                    position__isnull=True,
                    work_location__isnull=True,
                )
                | models.Q(
                    kind="POSITION",
                    department__isnull=True,
                    position__isnull=False,
                    work_location__isnull=True,
                )
                | models.Q(
                    kind="WORK_LOCATION",
                    department__isnull=True,
                    position__isnull=True,
                    work_location__isnull=False,
                ),
                name="approval_target_mapping_kind",
            ),
            models.CheckConstraint(
                condition=models.Q(version__gte=1, external_value__regex=r"\S"),
                name="approval_target_mapping_valid",
            ),
        ]

    def __str__(self):
        return f"ApprovalTargetMapping:{self.pk}"
