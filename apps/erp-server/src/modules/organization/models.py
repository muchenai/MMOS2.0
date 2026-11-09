import uuid

from django.core.exceptions import ValidationError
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
            ("manage_operating_calendar", "维护公司工作日历"),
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
    app_id = models.CharField(max_length=64, null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    tenant_key = models.CharField(max_length=128)
    external_id = models.CharField(max_length=128)
    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="feishu_department_mappings"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant_key", "external_id"],
                condition=models.Q(app_id__isnull=True),
                name="organization_feishu_external_unique",
            ),
            models.UniqueConstraint(
                fields=["tenant_key", "organization"],
                condition=models.Q(app_id__isnull=True),
                name="organization_feishu_org_unique",
            ),
            models.UniqueConstraint(
                fields=["app_id", "tenant_key", "external_id"], name="dept_mapping_external_uq"
            ),
            models.UniqueConstraint(
                fields=["app_id", "tenant_key", "organization"], name="dept_mapping_local_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(app_id__isnull=True)
                | models.Q(
                    app_id__regex=r"^\S+$",
                    tenant_key__regex=r"^\S+$",
                    external_id__regex=r"^\S+$",
                ),
                name="dept_mapping_scope_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(version__gte=1), name="dept_mapping_version_valid"
            ),
        ]

    def __str__(self):
        return f"{self.tenant_key} {self.external_id}"

    def clean(self):
        if (
            self.app_id is not None
            and self.organization_id
            and (
                self.organization.organization_type != "DEPARTMENT"
                or not self.organization.company_id
            )
        ):
            raise ValidationError({"organization": "必须映射到明确公司内的部门"})


class FeishuPositionMapping(models.Model):
    class ExternalValueType(models.TextChoices):
        JOB_TITLE = "JOB_TITLE", "通讯录职位文本"

    mapping_id = models.BigAutoField(primary_key=True)
    app_id = models.CharField(max_length=64)
    tenant_key = models.CharField(max_length=128)
    position = models.ForeignKey(Position, on_delete=models.PROTECT, related_name="feishu_mappings")
    external_value = models.CharField(max_length=128)
    external_value_type = models.CharField(max_length=32, choices=ExternalValueType.choices)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["app_id", "tenant_key", "position"], name="position_mapping_local_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    app_id__regex=r"^\S+$",
                    tenant_key__regex=r"^\S+$",
                    external_value__regex=r"\S",
                    external_value_type="JOB_TITLE",
                    version__gte=1,
                ),
                name="position_mapping_values_valid",
            ),
        ]

    def __str__(self):
        return f"FeishuPositionMapping:{self.pk}"

    def clean(self):
        if self.position_id and not self.position.company_id:
            raise ValidationError({"position": "职位必须有明确公司归属"})


class CompanyCalendarDay(models.Model):
    company = models.ForeignKey(Organization, on_delete=models.PROTECT)
    day = models.DateField()
    is_working_day = models.BooleanField()
    source = models.CharField(max_length=16, default="MANUAL")
    category = models.CharField(max_length=16, default="MANUAL")
    holiday_name = models.CharField(max_length=32, blank=True)
    dataset = models.ForeignKey(
        "HolidayCalendarDataset", null=True, blank=True, on_delete=models.PROTECT
    )
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "company_calendar_day"
        constraints = [
            models.UniqueConstraint(fields=["company", "day"], name="company_calendar_day_uq")
        ]

    def __str__(self):
        return f"CompanyCalendarDay:{self.pk}"


class HolidayCalendarDataset(models.Model):
    """Content-addressed source snapshot; never updated by calendar services."""

    year = models.PositiveIntegerField()
    digest = models.CharField(max_length=64)
    source_url = models.URLField(max_length=255)
    papers = models.JSONField()
    days = models.JSONField()
    fetched_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["year", "digest"], name="holiday_dataset_digest_uq")
        ]

    def __str__(self):
        return f"HolidayCalendarDataset:{self.pk}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("年度来源快照不可修改")
        return super().save(*args, **kwargs)


class CompanyCalendarPreview(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Organization, on_delete=models.PROTECT)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    dataset = models.ForeignKey(HolidayCalendarDataset, on_delete=models.PROTECT)
    fingerprint = models.CharField(max_length=64)
    business_day = models.DateField()
    changes = models.JSONField()
    manual_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    applied_at = models.DateTimeField(null=True, blank=True)
    result = models.JSONField(default=dict)

    class Meta:
        default_permissions = ()

    def __str__(self):
        return f"CompanyCalendarPreview:{self.pk}"


class CompanyCalendarSyncPolicy(models.Model):
    company = models.OneToOneField(Organization, on_delete=models.PROTECT)
    enabled = models.BooleanField(default=False)
    granted_by = models.ForeignKey("iam.User", null=True, blank=True, on_delete=models.PROTECT)
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)
    year_status = models.JSONField(default=dict)

    class Meta:
        default_permissions = ()

    def __str__(self):
        return f"CompanyCalendarSyncPolicy:{self.pk}"


class CompanyCalendarRefreshRun(models.Model):
    company = models.ForeignKey(Organization, on_delete=models.PROTECT)
    year = models.PositiveIntegerField()
    idempotency_key = models.CharField(max_length=100)
    policy_version = models.PositiveIntegerField()
    status = models.CharField(max_length=16, default="PENDING")
    attempts = models.PositiveSmallIntegerField(default=0)
    error_code = models.CharField(max_length=32, blank=True)
    checked_at = models.DateTimeField(auto_now=True)
    result = models.JSONField(default=dict)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["company", "idempotency_key"], name="calendar_refresh_key_uq"
            )
        ]

    def __str__(self):
        return f"CompanyCalendarRefreshRun:{self.pk}"


class WorkLocation(models.Model):
    """MMOS-12：人事维护统一地点；保留稳定编号，不按旧文本自动匹配人员。"""

    class Status(models.TextChoices):
        IN_USE = "IN_USE", "在用"
        PREPARING = "PREPARING", "筹备"
        ABANDONED = "ABANDONED", "弃用"

    class Mode(models.TextChoices):
        DATE_RANGE = "DATE_RANGE", "时间段"
        ALWAYS_ENABLED = "ALWAYS_ENABLED", "永久启用"
        ALWAYS_DISABLED = "ALWAYS_DISABLED", "永久停用"

    code = models.CharField(max_length=64, unique=True)
    name = models.CharField(max_length=128, unique=True)
    address = models.CharField(max_length=1000, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices)
    validity_mode = models.CharField(max_length=24, choices=Mode.choices)
    valid_from = models.DateField(null=True, blank=True)
    valid_until = models.DateField(null=True, blank=True)
    # MMOS-12 待接入：只保留来源值，不自动搬迁人员或改写历史。
    source_code = models.CharField(max_length=128, blank=True)
    source_changed_location = models.CharField(max_length=1000, blank=True)
    version = models.PositiveIntegerField(default=1)
    # 新增请求防重键与地点编号分开：请求重试不创建第二条地点。
    creation_key = models.UUIDField(unique=True, editable=False)
    created_by = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "organization_work_location"
        default_permissions = ()
        permissions = [
            ("view_work_locations", "查看工作地点"),
            ("create_work_location", "新增工作地点"),
            ("edit_work_location", "编辑工作地点"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["IN_USE", "PREPARING", "ABANDONED"]),
                name="work_location_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    validity_mode__in=["DATE_RANGE", "ALWAYS_ENABLED", "ALWAYS_DISABLED"]
                ),
                name="work_location_mode_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        validity_mode="DATE_RANGE",
                        valid_from__isnull=False,
                        valid_until__isnull=False,
                        valid_from__lte=models.F("valid_until"),
                    )
                    | models.Q(
                        validity_mode__in=["ALWAYS_ENABLED", "ALWAYS_DISABLED"],
                        valid_from__isnull=True,
                        valid_until__isnull=True,
                    )
                ),
                name="work_location_dates_valid",
            ),
        ]

    def __str__(self):
        return self.name
