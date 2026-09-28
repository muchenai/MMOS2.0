from django.db import models


class Organization(models.Model):
    organization_id = models.BigAutoField(primary_key=True)
    organization_code = models.CharField(max_length=64, unique=True)
    organization_name = models.CharField(max_length=128)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children"
    )
    organization_type = models.CharField(max_length=32, default="DEPARTMENT")
    status = models.CharField(max_length=16, default="ACTIVE")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "organization"
        permissions = [("manage_structure", "维护组织和职位结构")]

    def __str__(self):
        return f"{self.organization_code} {self.organization_name}"


class Position(models.Model):
    position_id = models.BigAutoField(primary_key=True)
    position_code = models.CharField(max_length=64, unique=True)
    position_name = models.CharField(max_length=128)
    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="positions"
    )
    position_type = models.CharField(max_length=32, default="REGULAR")
    status = models.CharField(max_length=16, default="ACTIVE")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.position_code} {self.position_name}"


class FeishuDepartmentMapping(models.Model):
    mapping_id = models.BigAutoField(primary_key=True)
    tenant_key = models.CharField(max_length=128)
    external_id = models.CharField(max_length=128)
    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="feishu_department_mappings"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant_key", "external_id"], name="organization_feishu_external_unique"
            ),
            models.UniqueConstraint(
                fields=["tenant_key", "organization"], name="organization_feishu_org_unique"
            ),
        ]

    def __str__(self):
        return f"{self.tenant_key} {self.external_id}"
