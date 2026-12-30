from django.conf import settings
from django.db import models
from django.db.models import Q

from erp_server.person_sensitive_permissions import PERSON_SENSITIVE_PERMISSIONS


class Person(models.Model):
    class ProbationStatus(models.TextChoices):
        UNKNOWN = "UNKNOWN", "未确认"
        PROBATION = "PROBATION", "试用期"
        REGULAR = "REGULAR", "已转正"

    class EmploymentStatus(models.TextChoices):
        PENDING_ONBOARDING = "PENDING_ONBOARDING", "待入职"
        EMPLOYED = "EMPLOYED", "在职"
        LEAVING = "LEAVING", "离职中"
        LEFT = "LEFT", "已离职"

    person_id = models.BigAutoField(primary_key=True)
    employee_no = models.CharField(max_length=64, unique=True, null=True, blank=True)
    name = models.CharField(max_length=128)
    person_type = models.CharField(max_length=32, default="INTERNAL")
    company = models.ForeignKey(
        "organization.Organization",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="company_people",
    )
    assignment_version = models.PositiveIntegerField(default=0)
    organization = models.ForeignKey(
        "organization.Organization",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="people",
    )
    position = models.ForeignKey(
        "organization.Position",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="people",
    )
    manager = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="direct_reports"
    )
    employment_type = models.CharField(max_length=32, default="FULL_TIME")
    job_level = models.CharField(max_length=32, blank=True, default="")
    hire_date = models.DateField(null=True, blank=True)
    probation_start_date = models.DateField(null=True, blank=True)
    first_work_date = models.DateField(null=True, blank=True)
    special_plans = models.JSONField(default=list, blank=True)
    work_experience_summary = models.TextField(null=True, blank=True, editable=False)
    status = models.CharField(max_length=32, default="ACTIVE")
    employment_status = models.CharField(
        max_length=18, choices=EmploymentStatus.choices, null=True, blank=True, default=None
    )
    probation_status = models.CharField(
        max_length=16, choices=ProbationStatus.choices, default=ProbationStatus.UNKNOWN
    )
    # 旧来源文字保留，不能按同名自动改绑到新清单。
    work_location = models.CharField(max_length=128, blank=True, default="")
    # 新稳定地点引用。写入要经人员办理或已核验审批服务，禁止普通表单直接改。
    work_location_ref = models.ForeignKey(
        "organization.WorkLocation",
        null=True,
        blank=True,
        editable=False,
        on_delete=models.PROTECT,
        related_name="referencing_people",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "person"
        permissions = [
            ("manage_people", "维护最小人员资料"),
            ("view_people", "查看人员"),
            ("create_person", "新增人员"),
            ("edit_person", "编辑人员资料"),
            ("set_person_status", "启停人员"),
            ("view_person_sensitive_profile", "查看人员证件资料"),
            ("view_person_material_attachments", "查看人员资料附件"),
            ("sync_person_attendance", "人事同步及重读人员飞书考勤"),
            ("view_people_dashboard", "查看人事看板"),
            *PERSON_SENSITIVE_PERMISSIONS,
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(probation_status__in=["UNKNOWN", "PROBATION", "REGULAR"]),
                name="person_probation_status_allowed",
            ),
            models.CheckConstraint(
                condition=(
                    Q(employment_status__in=["PENDING_ONBOARDING", "EMPLOYED", "LEAVING", "LEFT"])
                    | Q(employment_status__isnull=True)
                ),
                name="person_employment_status_allowed",
            ),
        ]
        indexes = [
            models.Index(
                fields=["company_id", "organization_id", "status"],
                name="hr_person_co_org_status_idx",
            ),
        ]

    def __str__(self):
        return f"{self.employee_no or 'NO-EMPLOYEE-NO'} {self.name}"


class PersonMonthlyCostLabel(models.Model):
    class LabelStatus(models.TextChoices):
        AUTO_STANDARD = "AUTO_STANDARD", "常规自动生效"
        SPECIAL_PLAN = "SPECIAL_PLAN", "特殊方案覆盖"
        MANUAL = "MANUAL", "人工纠错覆盖"
        CANCELLED = "CANCELLED", "已取消（转出至职能）"
        PENDING = "PENDING", "待补标签（交付缺失）"
        EXEMPT = "EXEMPT", "无标签（职能豁免）"

    person = models.ForeignKey(Person, on_delete=models.PROTECT, related_name="monthly_cost_labels")
    month = models.DateField()
    source_record_id = models.CharField(max_length=128, blank=True)
    delivery_line = models.CharField(max_length=128, blank=True)
    source_label = models.CharField(max_length=128, blank=True)
    manual_label = models.CharField(max_length=128, blank=True)
    label_status = models.CharField(max_length=24, blank=True, default="")
    write_source = models.CharField(max_length=64, blank=True, default="")
    reason = models.CharField(max_length=500, blank=True, default="")
    special_plan_id = models.BigIntegerField(null=True, blank=True)
    special_daily_rate = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "hr_person_monthly_cost_label"
        default_permissions = ()
        permissions = [("maintain_monthly_cost_label", "维护人员月度成本标签")]
        constraints = [
            models.UniqueConstraint(
                fields=["person", "month"], name="hr_person_cost_label_month_uq"
            ),
            models.UniqueConstraint(
                fields=["month", "source_record_id"],
                condition=~Q(source_record_id=""),
                name="hr_person_cost_label_record_uq",
            ),
        ]

    def __str__(self):
        return f"{self.person_id} {self.month:%Y-%m}"


class EmploymentAssignment(models.Model):
    assignment_id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey(
        "organization.Organization",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="company_assignments",
    )
    # NULL 表示历史证据未采集，禁止将当前名称补写为过去名称。
    company_name_snapshot = models.CharField(max_length=128, null=True, blank=True)
    department_name_snapshot = models.CharField(max_length=128, null=True, blank=True)
    position_name_snapshot = models.CharField(max_length=128, null=True, blank=True)
    manager_name_snapshot = models.CharField(max_length=128, null=True, blank=True)
    # 任职发生时的地点。已有历史段保留未知，不从当前地点反推。
    work_location = models.ForeignKey(
        "organization.WorkLocation", null=True, blank=True, on_delete=models.PROTECT
    )
    work_location_name_snapshot = models.CharField(max_length=128, null=True, blank=True)
    person = models.ForeignKey(Person, on_delete=models.PROTECT, related_name="assignments")
    organization = models.ForeignKey("organization.Organization", on_delete=models.PROTECT)
    position = models.ForeignKey(
        "organization.Position", null=True, blank=True, on_delete=models.PROTECT
    )
    manager = models.ForeignKey(
        Person, null=True, blank=True, on_delete=models.PROTECT, related_name="managed_assignments"
    )
    employment_type = models.CharField(max_length=32, default="FULL_TIME")
    job_level = models.CharField(max_length=32, blank=True, default="")
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    is_primary = models.BooleanField(default=True)
    status = models.CharField(max_length=16, default="ACTIVE")
    source_change_id = models.BigIntegerField(null=True, blank=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT
    )
    change_reason = models.CharField(max_length=1000, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "employment_assignment"
        permissions = [
            ("manage_assignment", "维护人员任职"),
            ("view_assignment_history", "查看任职历史"),
            ("change_primary_assignment", "变更主任职"),
            ("import_assignment_history", "依据材料补录历史任职"),
        ]
        indexes = [
            models.Index(
                fields=["person", "is_primary", "status", "effective_from"],
                name="hr_assign_person_primary_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["person"],
                condition=Q(is_primary=True, status="ACTIVE", effective_to__isnull=True),
                name="hr_one_current_primary_assignment",
            )
        ]

    def __str__(self):
        return f"{self.person_id} {self.effective_from}"
