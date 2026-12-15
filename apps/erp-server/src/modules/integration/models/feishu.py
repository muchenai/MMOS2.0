"""所属模块数据；历史 JSON 骨架仅保留存量结构，不代表业务实现完成。"""

from django.core.exceptions import ValidationError
from django.db import models


class FeishuTenant(models.Model):
    id = models.BigAutoField(primary_key=True)
    # 历史 JSON 空壳保留 NULL，不根据 details 猜测真实租户。
    tenant_key = models.CharField(max_length=128, null=True, blank=True, unique=True)
    name = models.CharField(max_length=128, blank=True, default="")
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "feishu_tenant"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(tenant_key__isnull=True) | models.Q(tenant_key__regex=r"^\S+$"),
                name="feishu_tenant_key_nonblank",
            ),
        ]

    def __str__(self):
        return f"FeishuTenant:{self.pk}"


class FeishuSyncConfig(models.Model):
    class AuthorityMode(models.TextChoices):
        INITIALIZING = "INITIALIZING", "首次导入待确认"
        ERP = "ERP", "ERP 主数据权威"

    id = models.BigAutoField(primary_key=True)
    app_id = models.CharField(max_length=64)
    tenant = models.ForeignKey(FeishuTenant, on_delete=models.PROTECT, related_name="sync_configs")
    company = models.ForeignKey("organization.Organization", on_delete=models.PROTECT)
    authority_mode = models.CharField(
        max_length=16,
        choices=AuthorityMode.choices,
        default=AuthorityMode.INITIALIZING,
    )
    version = models.PositiveIntegerField(default=1)
    read_enabled = models.BooleanField(default=False)
    writeback_enabled = models.BooleanField(default=False)
    approval_enabled = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "feishu_sync_config"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["app_id", "tenant"], name="sync_config_app_tenant_uq"),
            models.CheckConstraint(
                condition=models.Q(app_id__regex=r"^\S+$"), name="sync_config_app_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(version__gte=1), name="sync_config_version_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(authority_mode__in=["INITIALIZING", "ERP"]),
                name="sync_config_authority_valid",
            ),
        ]

    def __str__(self):
        return f"FeishuSyncConfig:{self.pk}"

    def clean(self):
        if self.tenant_id and not self.tenant.tenant_key:
            raise ValidationError({"tenant": "历史租户未核实，不能用作同步配置"})
        if self.company_id and (
            self.company.organization_type != "COMPANY"
            or self.company.company_id is not None
            or self.company.parent_id is not None
            or self.company.status != "ACTIVE"
        ):
            raise ValidationError({"company": "必须指定有效的公司根节点"})


class FeishuAvatar(models.Model):
    """One replaceable thumbnail per verified application, tenant, account and employee."""

    identity_digest = models.CharField(max_length=64, primary_key=True)
    content_digest = models.CharField(max_length=64)
    storage_name = models.CharField(max_length=256)
    refreshed_at = models.DateTimeField()

    class Meta:
        db_table = "feishu_avatar"
        default_permissions = ()

    def __str__(self):
        return f"FeishuAvatar:{self.pk[:12]}"


class FeishuPersonMapping(models.Model):
    id = models.BigAutoField(primary_key=True)
    app_id = models.CharField(max_length=64)
    tenant = models.ForeignKey(
        FeishuTenant, on_delete=models.PROTECT, related_name="person_mappings"
    )
    person = models.ForeignKey(
        "hr.Person", on_delete=models.PROTECT, related_name="feishu_mappings"
    )
    open_id = models.CharField(max_length=128)
    user_id = models.CharField(max_length=128, null=True, blank=True)
    union_id = models.CharField(max_length=128, null=True, blank=True)
    employee_no_snapshot = models.CharField(max_length=64)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "feishu_person_mapping"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["app_id", "tenant", "open_id"], name="person_mapping_open_uq"
            ),
            models.UniqueConstraint(
                fields=["app_id", "tenant", "person"], name="person_mapping_local_uq"
            ),
            models.UniqueConstraint(
                fields=["app_id", "tenant", "user_id"],
                condition=models.Q(user_id__isnull=False),
                name="person_mapping_user_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    app_id__regex=r"^\S+$",
                    open_id__regex=r"^\S+$",
                    employee_no_snapshot__regex=r"^\S+$",
                    version__gte=1,
                ),
                name="person_mapping_ids_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(user_id__isnull=True) | models.Q(user_id__regex=r"^\S+$"),
                name="person_mapping_user_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(union_id__isnull=True) | models.Q(union_id__regex=r"^\S+$"),
                name="person_mapping_union_valid",
            ),
        ]

    def __str__(self):
        return f"FeishuPersonMapping:{self.pk}"

    def clean(self):
        if self.tenant_id and not self.tenant.tenant_key:
            raise ValidationError({"tenant": "必须关联已核实的租户"})
        if self.person_id and (
            self.person.employee_no != self.employee_no_snapshot
            or not self.person.company_id
            or self.person.person_type != "INTERNAL"
        ):
            raise ValidationError({"person": "人员与员工编号快照或公司归属不一致"})
