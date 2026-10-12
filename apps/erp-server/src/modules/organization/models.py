from django.db import models


class Organization(models.Model):
    organization_id = models.BigAutoField(primary_key=True)
    organization_code = models.CharField(max_length=64, unique=True)
    organization_name = models.CharField(max_length=128)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children"
    )
    organization_type = models.CharField(max_length=32, default="DEPARTMENT")
    company = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="company_departments"
    )
    version = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=16, default="ACTIVE")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "organization"
        permissions = [
            ("manage_structure", "维护组织和职位结构"),
            ("view_companies", "查看公司"),
            ("create_company", "初始化公司"),
            ("edit_company", "编辑公司资料"),
            ("set_company_status", "启停公司"),
            ("view_departments", "查看部门"),
            ("create_department", "新增部门"),
            ("edit_department", "编辑部门资料"),
            ("reparent_department", "调整部门层级"),
            ("set_department_status", "启停部门"),
        ]

    def __str__(self):
        return f"{self.organization_code} {self.organization_name}"


class Position(models.Model):
    position_id = models.BigAutoField(primary_key=True)
    position_code = models.CharField(max_length=64, unique=True)
    position_name = models.CharField(max_length=128)
    organization = models.ForeignKey(
        Organization, null=True, blank=True, on_delete=models.PROTECT, related_name="positions"
    )
    position_type = models.CharField(max_length=32, default="REGULAR")
    company = models.ForeignKey(
        Organization,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="company_positions",
    )
    version = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=16, default="ACTIVE")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        permissions = [
            ("view_positions", "查看职位"),
            ("create_position", "新增职位"),
            ("edit_position", "编辑职位资料"),
            ("set_position_status", "启停职位"),
        ]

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
