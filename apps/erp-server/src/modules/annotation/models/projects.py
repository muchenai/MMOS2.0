"""所属模块数据；历史 JSON 骨架仅保留存量结构，不代表业务实现完成。"""

from django.db import models

from ..project_status import PROJECT_STATUS_VALUES, ProjectStatus


class Project(models.Model):
    project_id = models.BigAutoField(primary_key=True)
    project_code = models.CharField(max_length=64, unique=True)
    project_name = models.CharField(max_length=200)
    customer = models.ForeignKey("Customer", on_delete=models.PROTECT, related_name="projects")
    status = models.CharField(
        max_length=32,
        choices=ProjectStatus.choices,
        default=ProjectStatus.WAITING_TRIAL,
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
    version = models.PositiveIntegerField(default=1)
    is_legacy = models.BooleanField(default=True)
    commercial_workflow_version = models.PositiveSmallIntegerField(default=1)
    execution_plan = models.TextField(blank=True)
    terminal = models.CharField(max_length=200, blank=True)
    customer_manager = models.CharField(max_length=200, blank=True)
    project_tag = models.CharField(max_length=1000, blank=True)
    pa = models.ForeignKey(
        "hr.Person", null=True, blank=True, on_delete=models.PROTECT, related_name="pa_projects"
    )
    qa_lead = models.ForeignKey(
        "hr.Person", null=True, blank=True, on_delete=models.PROTECT, related_name="qa_projects"
    )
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
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(commercial_workflow_version__in=[1, 2]),
                name="project_commercial_workflow_valid",
            ),
            models.CheckConstraint(
                condition=~models.Q(parent=models.F("project_id")),
                name="project_not_own_parent",
            ),
            models.CheckConstraint(
                condition=models.Q(is_legacy=True)
                | models.Q(requirement__isnull=False, pm__isnull=False),
                name="project_v1_required_links",
            ),
            models.CheckConstraint(
                condition=models.Q(is_legacy=True) | models.Q(status__in=PROJECT_STATUS_VALUES),
                name="project_status_valid_for_nonlegacy",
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


class ProjectRequirement(models.Model):
    id = models.BigAutoField(primary_key=True)
    requirement_code = models.CharField(max_length=64, unique=True, null=True, blank=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    source_text = models.TextField(blank=True)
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

    def __str__(self):
        return f"ProjectRequirement:{self.pk}"


class ProjectInitiationRequest(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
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

    class Meta:
        db_table = "project_initiation_request"
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="project_creation_actor_key_uq"
            )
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
