"""非交互主体的单应用、单租户、单公司、单异动类型授权。"""

from django.conf import settings
from django.db import models


class IntegrationAuthorityGrant(models.Model):
    class Operation(models.TextChoices):
        PROBATION_CONVERSION = "PROBATION_CONVERSION", "转正"
        POSITION_TRANSFER = "POSITION_TRANSFER", "调岗"
        WORK_LOCATION_CHANGE = "WORK_LOCATION_CHANGE", "工作地点变更"
        DEPARTMENT_TRANSFER = "DEPARTMENT_TRANSFER", "调部门"
        RESIGNATION = "RESIGNATION", "离职"
        PERSONAL_INFO_CHANGE = "PERSONAL_INFO_CHANGE", "个人信息变更"

    principal = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="integration_authorities"
    )
    app_id = models.CharField(max_length=64)
    tenant_key = models.CharField(max_length=128)
    company = models.ForeignKey("organization.Organization", on_delete=models.PROTECT)
    operation = models.CharField(max_length=32, choices=Operation.choices)
    is_active = models.BooleanField(default=True)
    valid_until = models.DateTimeField()
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["principal", "app_id", "tenant_key", "company", "operation"],
                name="iam_integration_authority_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    operation__in=[
                        "PROBATION_CONVERSION",
                        "POSITION_TRANSFER",
                        "DEPARTMENT_TRANSFER",
                        "WORK_LOCATION_CHANGE",
                        "RESIGNATION",
                        "PERSONAL_INFO_CHANGE",
                    ]
                ),
                name="iam_integration_operation_known",
            ),
            models.CheckConstraint(
                condition=models.Q(app_id__regex=r"^\S+$", tenant_key__regex=r"^\S+$"),
                name="iam_integration_identity_nonempty",
            ),
            models.CheckConstraint(
                condition=models.Q(version__gte=1), name="iam_integration_version"
            ),
        ]

    def __str__(self):
        return f"IntegrationAuthorityGrant:{self.pk}"
