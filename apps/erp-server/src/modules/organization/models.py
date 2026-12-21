import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Trim


class ResourceStatus(models.TextChoices):
    # 仅描述MMOS自己的目标状态，不拿它限制飞书原始来源字符串。
    ACTIVE = "ACTIVE", "启用"
    INACTIVE = "INACTIVE", "停用"


class ResourceValidityMode(models.TextChoices):
    DATE_RANGE = "DATE_RANGE", "时间段"
    ALWAYS_ENABLED = "ALWAYS_ENABLED", "永久启用"
    ALWAYS_DISABLED = "ALWAYS_DISABLED", "永久停用"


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
    # 排序只决定显示位置，不改变部门上下级。
    sort_order = models.PositiveIntegerField(default=0)
    remarks = models.CharField(max_length=1000, blank=True)
    # 部门经理绑定账号；员工自己的直属经理仍由HR任职维护。
    manager_user = models.ForeignKey(
        "iam.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="managed_departments",
    )
    # 只保留已有任职的资格，不授予任何新权限。
    # 迁移前已停用的旧记录会设为False，防止更新后悄悄恢复访问。
    assignment_access_preserved = models.BooleanField(default=True, editable=False)
    deleted_at = models.DateTimeField(null=True, blank=True, editable=False)
    creation_key = models.UUIDField(null=True, unique=True, editable=False)
    creation_actor = models.ForeignKey(
        "iam.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="created_departments",
    )
    version = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=16, choices=ResourceStatus.choices, default="ACTIVE")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "organization"
        constraints = [
            models.UniqueConstraint(
                models.F("company"),
                models.F("parent"),
                Trim("organization_name"),
                condition=models.Q(organization_type="DEPARTMENT", deleted_at__isnull=True),
                name="department_live_sibling_name_unique",
            )
        ]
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
            ("delete_department", "删除部门"),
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
    # 新确认的所属部门与旧organization字段分开，不猜旧数据含义。
    department = models.ForeignKey(
        Organization,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="confirmed_positions",
    )
    # 默认经理只是岗位配置，不自动覆盖员工当前任职。
    default_manager = models.ForeignKey(
        "hr.Person",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="default_managed_positions",
    )
    validity_mode = models.CharField(
        max_length=24, choices=ResourceValidityMode.choices, blank=True
    )
    valid_from = models.DateField(null=True, blank=True)
    valid_until = models.DateField(null=True, blank=True)
    # 来源选项未核实前仅保留原值，不开放手工编造选项。
    key_position_type = models.CharField(max_length=128, blank=True)
    bonus_level = models.CharField(max_length=128, blank=True)
    # 只保留已有任职的资格，不授予任何新权限。
    # 迁移前已停用的旧记录会设为False，防止更新后悄悄恢复访问。
    assignment_access_preserved = models.BooleanField(default=True, editable=False)
    deleted_at = models.DateTimeField(null=True, blank=True, editable=False)
    creation_key = models.UUIDField(null=True, unique=True, editable=False)
    creation_actor = models.ForeignKey(
        "iam.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="created_positions",
    )
    version = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=16, choices=ResourceStatus.choices, default="ACTIVE")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                models.F("department"),
                Trim("position_name"),
                condition=models.Q(department__isnull=False, deleted_at__isnull=True),
                name="position_live_department_name_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    validity_mode="", valid_from__isnull=True, valid_until__isnull=True
                )
                | models.Q(
                    validity_mode__in=["ALWAYS_ENABLED", "ALWAYS_DISABLED"],
                    valid_from__isnull=True,
                    valid_until__isnull=True,
                )
                | models.Q(
                    validity_mode="DATE_RANGE",
                    valid_from__isnull=False,
                    valid_until__isnull=False,
                    valid_from__lte=models.F("valid_until"),
                ),
                name="position_validity_config_valid",
            ),
        ]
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
    is_statutory_paid_holiday = models.BooleanField(default=False)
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


class CompanyStatutoryPaidMonth(models.Model):
    """企业月度国家法定带薪节假日（算薪 N 列）数据库核准记录。"""

    company = models.ForeignKey(Organization, on_delete=models.PROTECT)
    month = models.DateField()
    calendar_digest = models.CharField(max_length=64)
    paid_dates = models.JSONField(default=list)
    source_ref = models.CharField(max_length=128)
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["company", "month"], name="company_statutory_paid_month_uq"
            )
        ]

    def __str__(self):
        return f"CompanyStatutoryPaidMonth:{self.company_id}:{self.month:%Y-%m}"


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
    """维护人事统一地点清单，使用稳定编号关联人员。"""

    class Status(models.TextChoices):
        IN_USE = "IN_USE", "在用"
        PREPARING = "PREPARING", "筹备"
        ABANDONED = "ABANDONED", "弃用"

    class Mode(models.TextChoices):
        DATE_RANGE = "DATE_RANGE", "时间段"
        ALWAYS_ENABLED = "ALWAYS_ENABLED", "永久启用"
        ALWAYS_DISABLED = "ALWAYS_DISABLED", "永久停用"

    # 地点自己的稳定编号：改名后仍用同一个编号。
    code = models.CharField(max_length=64, unique=True)
    # 名称只在未删除的清单中全局唯一，前后空格由输入校验清除。
    name = models.CharField(max_length=128)
    # 逻辑删除保留编号和请求键，避免旧请求重试复活已删除的地点。
    deleted_at = models.DateTimeField(null=True, blank=True, editable=False)
    # 线上地点允许来源填写“无”，不凭名称编造线下地址。
    address = models.CharField(max_length=1000, blank=True)
    # 业务状态与日期有效期分开：筹备、弃用都不能被新业务选择。
    status = models.CharField(max_length=16, choices=Status.choices)
    # 有效性模式决定按日期判断，还是永久启用/停用。
    validity_mode = models.CharField(max_length=24, choices=Mode.choices)
    # 时间段含开始和结束当天；永久模式下两个日期都留空。
    valid_from = models.DateField(null=True, blank=True)
    valid_until = models.DateField(null=True, blank=True)
    # 保留原始地点来源，供后续核对。
    source_code = models.CharField(max_length=128, blank=True)
    source_changed_location = models.CharField(max_length=1000, blank=True)
    # 每次修改递增，旧页面携带旧版本提交时会被拒绝。
    version = models.PositiveIntegerField(default=1)
    # 新增请求防重键与地点编号分开：请求重试不创建第二条地点。
    creation_key = models.UUIDField(unique=True, editable=False)
    # 记录创建人，仅用于来源留痕与新增请求重试核对。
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
            ("delete_work_location", "删除工作地点"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["name"],
                condition=models.Q(deleted_at__isnull=True),
                name="work_location_live_name_unique",
            ),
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
