"""所属模块数据；历史 JSON 骨架仅保留存量结构，不代表业务实现完成。"""

from django.db import models
from django.db.models.functions import NullIf

from erp_server.project_member_catalog import DELEGATION_PERMISSIONS

from ..project_names import project_name_key
from ..project_status import PROJECT_STATUS_VALUES, ProjectStatus


class ProjectType(models.TextChoices):
    ORDINARY = "ORDINARY", "普通项目"
    SUBPROJECT = "SUBPROJECT", "子项目"


class ProjectOrigin(models.TextChoices):
    NATIVE = "NATIVE", "原生项目"
    HISTORICAL_IMPORT = "HISTORICAL_IMPORT", "历史导入"


class Project(models.Model):
    project_id = models.BigAutoField(primary_key=True)
    project_code = models.CharField(max_length=64, unique=True)
    project_name = models.CharField(max_length=200)
    project_origin = models.CharField(
        max_length=32, choices=ProjectOrigin.choices, default=ProjectOrigin.NATIVE
    )
    historical_import_metadata = models.JSONField(default=dict, blank=True)
    project_type = models.CharField(
        max_length=16, choices=ProjectType.choices, default=ProjectType.ORDINARY
    )
    customer = models.ForeignKey("Customer", on_delete=models.PROTECT, related_name="projects")
    company = models.ForeignKey(
        "CustomerCompany", null=True, blank=True, on_delete=models.PROTECT, related_name="projects"
    )
    status = models.CharField(
        max_length=32,
        choices=ProjectStatus.choices,
        default=ProjectStatus.TRIAL,
    )
    started_on = models.DateField(null=True, blank=True)
    ended_on = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    requirement = models.ForeignKey(
        "ProjectRequirement",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="projects",
    )
    purpose = models.CharField(max_length=1000, blank=True)
    pm = models.ForeignKey(
        "hr.Person",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="managed_projects",
    )
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="children",
    )
    remarks = models.CharField(max_length=4000, blank=True)
    management_document_url = models.URLField(max_length=2000, blank=True)
    key_progress = models.CharField(max_length=4000, blank=True)
    business_type = models.CharField(max_length=100, blank=True)
    confidentiality_level = models.CharField(max_length=100, blank=True)
    risk_level = models.CharField(max_length=100, null=True, blank=True)
    # 项目当前采用的报价人效（件/人/小时），仅计件项目有意义；空值表示未填写。
    quoted_efficiency = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    member_permission_defaults = models.JSONField(default=dict, blank=True)
    member_permission_revision = models.PositiveBigIntegerField(default=0)
    is_legacy = models.BooleanField(default=True)
    commercial_workflow_version = models.PositiveSmallIntegerField(default=1)
    flow_revision = models.PositiveSmallIntegerField(default=1)
    requires_trial = models.BooleanField(null=True)
    quotation_timing = models.CharField(
        max_length=32,
        blank=True,
        choices=[
            ("BEFORE_START", "启动前报价"),
            ("DEFERRED_BEFORE_ACCEPTANCE", "验收前补价"),
        ],
    )
    first_started_at = models.DateTimeField(null=True, blank=True)
    execution_plan = models.TextField(blank=True)
    terminal = models.CharField(max_length=200, blank=True)
    customer_manager = models.CharField(max_length=200, blank=True)
    project_tag = models.CharField(max_length=1000, blank=True)
    deputy_pm = models.ForeignKey(
        "hr.Person", null=True, blank=True, on_delete=models.PROTECT, related_name="deputy_projects"
    )
    mentor_pm = models.ForeignKey(
        "hr.Person",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="mentored_projects",
    )

    class Meta:
        db_table = "project"
        permissions = [
            ("manage_all_projects", "PMO 全量管理项目和需求"),
            ("direct_create_project", "直接立项"),
            ("view_project_history", "查看项目历史"),
            ("edit_project_basics", "维护基础资料"),
            ("update_project_progress", "更新项目进展"),
            ("reassign_project", "改派 PM"),
            ("view_settlement_summary", "查看财务汇总"),
            ("establish_project", "确认立项"),
            ("start_project_execution", "开始执行"),
            ("request_final_acceptance", "发起最终验收"),
            ("reopen_project_execution", "退回执行"),
            ("start_project_settlement", "进入结算"),
            ("close_project", "结项"),
            ("close_project_manually", "手动结束项目"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(project_origin__in=ProjectOrigin.values),
                name="project_origin_valid",
            ),
            models.CheckConstraint(
                condition=~models.Q(project_origin=ProjectOrigin.HISTORICAL_IMPORT)
                | (
                    models.Q(
                        is_legacy=False,
                        requirement__isnull=True,
                        pm__isnull=False,
                    )
                    & (
                        models.Q(project_type=ProjectType.ORDINARY, parent__isnull=True)
                        | models.Q(project_type=ProjectType.SUBPROJECT, parent__isnull=False)
                    )
                ),
                name="project_historical_import_links",
            ),
            models.UniqueConstraint(
                project_name_key("project_name"), name="project_name_normalized_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(commercial_workflow_version__in=[1, 2]),
                name="project_commercial_workflow_valid",
            ),
            models.CheckConstraint(
                condition=~models.Q(parent=models.F("project_id")),
                name="project_not_own_parent",
            ),
            models.CheckConstraint(
                condition=models.Q(project_type=ProjectType.ORDINARY)
                & (
                    models.Q(is_legacy=True)
                    | models.Q(requirement__isnull=False, pm__isnull=False)
                    | models.Q(requires_trial__isnull=False, parent__isnull=True, pm__isnull=False)
                    | models.Q(project_origin=ProjectOrigin.HISTORICAL_IMPORT, pm__isnull=False)
                )
                | (
                    models.Q(
                        project_type=ProjectType.SUBPROJECT,
                        is_legacy=False,
                        parent__isnull=False,
                        pm__isnull=False,
                    )
                    & (models.Q(requirement__isnull=True) | models.Q(requires_trial__isnull=False))
                ),
                name="project_v1_required_links",
            ),
            models.CheckConstraint(
                condition=models.Q(is_legacy=True) | models.Q(status__in=PROJECT_STATUS_VALUES),
                name="project_status_valid_for_nonlegacy",
            ),
            models.CheckConstraint(
                condition=models.Q(quoted_efficiency__isnull=True)
                | models.Q(quoted_efficiency__gt=0),
                name="project_quoted_efficiency_positive",
            ),
        ]

    def __str__(self):
        return f"Project:{self.pk}"


class ProjectStatusHistory(models.Model):
    history_id = models.BigAutoField(primary_key=True)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="status_history")
    from_status = models.CharField(max_length=32, choices=ProjectStatus.choices, blank=True)
    to_status = models.CharField(max_length=32, choices=ProjectStatus.choices)
    changed_by_id = models.BigIntegerField(null=True, blank=True)
    changed_at = models.DateTimeField(auto_now_add=True)
    reason = models.TextField(blank=True)

    class Meta:
        db_table = "project_status_history"
        indexes = [models.Index(fields=["project", "changed_at"])]

    def __str__(self):
        return f"ProjectStatusHistory:{self.pk}"


class ProjectManualClosure(models.Model):
    project = models.OneToOneField(Project, on_delete=models.PROTECT, related_name="manual_closure")
    history = models.OneToOneField(ProjectStatusHistory, on_delete=models.PROTECT)
    terminated = models.JSONField(default=dict)

    def __str__(self):
        return f"ProjectManualClosure:{self.pk}"


class ProjectRoleAssignment(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="role_assignments")
    person = models.ForeignKey(
        "hr.Person", on_delete=models.PROTECT, related_name="project_role_assignments"
    )
    role = models.CharField(max_length=2, choices=[("PA", "PA"), ("QA", "QA")])
    permission_overrides = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey("iam.User", null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        permissions = DELEGATION_PERMISSIONS
        constraints = [
            models.UniqueConstraint(
                fields=["project", "person", "role"], name="project_person_role_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(role__in=["PA", "QA"]), name="project_assignment_role_valid"
            ),
        ]

    def __str__(self):
        return f"ProjectRoleAssignment:{self.pk}"


class ProjectRequirement(models.Model):
    creation_token = models.CharField(max_length=128, unique=True, null=True, blank=True)
    creation_fingerprint = models.CharField(max_length=64, blank=True)
    id = models.BigAutoField(primary_key=True)
    requirement_code = models.CharField(max_length=64, unique=True, null=True, blank=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    source_text = models.TextField(blank=True)
    flow_revision = models.PositiveSmallIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    name = models.CharField(max_length=200, blank=True)
    customer = models.ForeignKey(
        "Customer", null=True, blank=True, on_delete=models.PROTECT, related_name="requirements"
    )
    business_type = models.CharField(max_length=100, blank=True)
    pricing_method = models.CharField(max_length=200, blank=True)
    confidentiality_level = models.CharField(max_length=100, blank=True)
    business_tags = models.CharField(max_length=1000, blank=True)
    domain_knowledge = models.CharField(max_length=2000, blank=True)
    languages = models.CharField(max_length=500, blank=True)
    tool_capabilities = models.CharField(max_length=2000, blank=True)
    rule_document_url = models.URLField(max_length=2000, blank=True)
    claim_deadline = models.DateField(null=True, blank=True)
    # Legacy dates have no known hour and deliberately do not enable expiry.
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    unpublished_at = models.DateTimeField(null=True, blank=True)
    unpublish_reason = models.CharField(max_length=1000, blank=True)
    unpublish_source = models.CharField(max_length=16, blank=True)
    personnel_profile = models.CharField(max_length=4000, blank=True)
    headcount = models.PositiveIntegerField(null=True, blank=True)
    personnel_level = models.CharField(max_length=200, blank=True)
    expected_city = models.CharField(max_length=200, blank=True)
    resource_start_date = models.DateField(null=True, blank=True)
    resource_end_date = models.DateField(null=True, blank=True)
    target_efficiency = models.CharField(max_length=2000, blank=True)
    target_accuracy = models.CharField(max_length=2000, blank=True)
    accepts_part_time = models.BooleanField(null=True, blank=True)
    daily_hours = models.CharField(max_length=1000, blank=True)
    version = models.PositiveIntegerField(default=1)
    is_legacy = models.BooleanField(default=True)

    class Meta:
        db_table = "project_requirement"
        constraints = [
            models.UniqueConstraint(
                NullIf(project_name_key("name"), models.Value("")),
                name="requirement_name_normalized_uq",
            )
        ]
        permissions = [
            ("view_available_requirements", "查看可承接需求"),
            ("view_all_requirements", "查看全部需求"),
            ("create_requirement", "新建需求"),
            ("edit_requirement", "编辑需求"),
            ("submit_requirement", "提交需求"),
            ("claim_requirement", "承接需求"),
        ]

    def __str__(self):
        return f"ProjectRequirement:{self.pk}"


class ProjectInitiationRequest(models.Model):
    id = models.BigAutoField(primary_key=True)
    # Blank identifies pre-unification records. Referencing a prior requirement
    # must not transfer its claim, which is keyed by the requirement FK below.
    initiation_source = models.CharField(max_length=24, blank=True)
    source_requirement = models.ForeignKey(
        ProjectRequirement,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="referencing_applications",
    )
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    flow_revision = models.PositiveSmallIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    project = models.OneToOneField(
        Project, null=True, blank=True, on_delete=models.PROTECT, related_name="initiation"
    )
    requirement = models.ForeignKey(
        ProjectRequirement,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="initiation_requests",
    )
    responsible_pm = models.ForeignKey(
        "hr.Person",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="project_initiation_requests",
    )
    version = models.PositiveIntegerField(default=1)
    actor = models.ForeignKey("iam.User", null=True, blank=True, on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=128, null=True, blank=True)
    request_hash = models.CharField(max_length=64, blank=True)
    snapshot = models.JSONField(default=dict)
    project_type = models.CharField(
        max_length=16, choices=ProjectType.choices, default=ProjectType.ORDINARY
    )
    parent = models.ForeignKey(
        Project,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="subproject_applications",
    )
    parent_version = models.PositiveIntegerField(null=True, blank=True)
    inheritance_snapshot = models.JSONField(default=dict)
    quotation = models.JSONField(null=True, blank=True)

    class Meta:
        db_table = "project_initiation_request"
        permissions = [
            ("assign_application_pm", "PMO发起立项并指定PM"),
            ("create_subproject", "创建子项目申请"),
            ("view_application", "查看申请"),
            ("edit_application", "编辑申请"),
            ("submit_application", "提交审核"),
            ("withdraw_application", "撤回本人申请"),
            ("force_withdraw_application", "强制撤回申请"),
            ("approve_application", "审核通过"),
            ("return_application", "审核退回"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(project_type=ProjectType.ORDINARY)
                | (
                    models.Q(
                        project_type=ProjectType.SUBPROJECT,
                        parent__isnull=False,
                        responsible_pm__isnull=False,
                        actor__isnull=False,
                        parent_version__isnull=False,
                    )
                    & (
                        models.Q(requirement__isnull=True)
                        | models.Q(initiation_source__in=["DIRECT_INITIATION", "REQUIREMENT_CLAIM"])
                    )
                ),
                name="application_subproject_required_links",
            ),
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="project_creation_actor_key_uq"
            ),
        ]

    def __str__(self):
        return f"ProjectInitiationRequest:{self.pk}"


class ProjectCodeSequence(models.Model):
    prefix = models.CharField(max_length=16)
    business_date = models.DateField()
    value = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["prefix", "business_date"], name="project_prefix_day_sequence_uq"
            )
        ]

    def __str__(self):
        return f"ProjectCodeSequence:{self.pk}"


class ProjectAcceptance(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "project_acceptance"

    def __str__(self):
        return f"ProjectAcceptance:{self.pk}"


class ProjectDailyOperation(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "project_daily_operation"

    def __str__(self):
        return f"ProjectDailyOperation:{self.pk}"


class ProjectRiskReview(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "project_risk_review"

    def __str__(self):
        return f"ProjectRiskReview:{self.pk}"


class ProjectDailyOutputSummary(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "project_daily_output_summary"

    def __str__(self):
        return f"ProjectDailyOutputSummary:{self.pk}"


class ProjectCost(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "project_cost"

    def __str__(self):
        return f"ProjectCost:{self.pk}"
