"""所属模块数据；历史 JSON 骨架仅保留存量结构，不代表业务实现完成。"""

from django.db import models


class ApprovalDefinition(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "approval_definition"

    def __str__(self):
        return f"ApprovalDefinition:{self.pk}"


class ApprovalInstance(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    approval_type = models.CharField(max_length=64, blank=True)
    object_type = models.CharField(max_length=64, blank=True)
    object_id = models.BigIntegerField(null=True, blank=True)
    current_round = models.PositiveIntegerField(default=0)
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "approval_instance"
        constraints = [
            models.UniqueConstraint(
                fields=["approval_type", "object_type", "object_id"],
                condition=models.Q(object_id__isnull=False),
                name="approval_instance_business_object_uq",
            )
        ]

    def __str__(self):
        return f"ApprovalInstance:{self.pk}"


class ApprovalTask(models.Model):
    progress = models.JSONField(default=dict, blank=True)
    quotation_policy_version = models.ForeignKey(
        "QuotationApprovalPolicyVersion", null=True, blank=True, on_delete=models.PROTECT
    )
    routing_version = models.ForeignKey(
        "ProjectApprovalPolicyVersion", null=True, blank=True, on_delete=models.PROTECT
    )
    assignment_version = models.PositiveIntegerField(default=0)
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    instance = models.ForeignKey(
        ApprovalInstance, null=True, blank=True, on_delete=models.PROTECT, related_name="tasks"
    )
    initiator = models.ForeignKey(
        "iam.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="initiated_approval_tasks",
    )
    handled_by = models.ForeignKey(
        "iam.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="handled_approval_tasks",
    )
    round = models.PositiveIntegerField(default=0)
    handled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "approval_task"
        permissions = [
            ("view_project_team_history", "查看项目团队已处理"),
            ("view_hr_team_history", "查看人事团队已处理"),
            ("view_finance_team_history", "查看财务团队已处理"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["instance", "round"],
                condition=models.Q(instance__isnull=False),
                name="approval_task_instance_round_uq",
            )
        ]

    def __str__(self):
        return f"ApprovalTask:{self.pk}"


class ApprovalAction(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    instance = models.ForeignKey(
        ApprovalInstance,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="actions",
    )
    actor = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="approval_actions"
    )
    decision = models.CharField(max_length=32, blank=True)
    reason = models.TextField(blank=True)
    round = models.PositiveIntegerField(default=0)
    application_version = models.PositiveIntegerField(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "approval_action"
        constraints = [
            models.UniqueConstraint(
                fields=["instance", "round"],
                condition=models.Q(instance__isnull=False),
                name="approval_action_instance_round_uq",
            )
        ]

    def __str__(self):
        return f"ApprovalAction:{self.pk}"


class ProjectApprovalPolicy(models.Model):
    project_type = models.CharField(max_length=16, unique=True)
    version = models.PositiveIntegerField(default=0)
    enabled = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(project_type__in=["ORDINARY", "SUBPROJECT"]),
                name="approval_policy_fixed_type",
            )
        ]
        permissions = [
            ("configure_project_approval", "配置项目审批"),
            ("reassign_project_approval", "转派项目审批"),
        ]

    def __str__(self):
        return self.project_type


class ProjectApprovalPolicyVersion(models.Model):
    policy = models.ForeignKey(
        ProjectApprovalPolicy, on_delete=models.PROTECT, related_name="versions"
    )
    version = models.PositiveIntegerField()
    enabled = models.BooleanField()
    sources = models.JSONField(default=dict)
    preview = models.JSONField(default=list)
    reason = models.CharField(max_length=1000)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["policy", "version"], name="approval_policy_version_uq")
        ]

    def __str__(self):
        return f"{self.policy_id}:{self.version}"


class ProjectTaskAssignment(models.Model):
    task = models.ForeignKey(ApprovalTask, on_delete=models.PROTECT, related_name="assignments")
    version = models.PositiveIntegerField()
    candidates = models.JSONField(default=list)
    sources = models.JSONField(default=dict)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    reason = models.CharField(max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["task", "version"], name="approval_task_assignment_version_uq"
            )
        ]

    def __str__(self):
        return f"{self.task_id}:{self.version}"


class QuotationApprovalPolicy(models.Model):
    class Kind(models.TextChoices):
        ORDINARY_QUOTATION = "ORDINARY_QUOTATION", "普通项目首次报价"
        SUBPROJECT_INITIAL = "SUBPROJECT_INITIAL", "子项目立项及初始报价"
        QUOTATION_AMENDMENT = "QUOTATION_AMENDMENT", "已生效报价修改"

    class Mode(models.TextChoices):
        REQUIRED = "REQUIRED", "必须审批"
        AUTHORIZED_BYPASS = "AUTHORIZED_BYPASS", "按免审权限处理"

    kind = models.CharField(max_length=32, choices=Kind.choices, unique=True)
    mode = models.CharField(max_length=32, choices=Mode.choices, default=Mode.AUTHORIZED_BYPASS)
    version = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    kind__in=["ORDINARY_QUOTATION", "SUBPROJECT_INITIAL", "QUOTATION_AMENDMENT"]
                ),
                name="quotation_policy_fixed_kind",
            ),
            models.CheckConstraint(
                condition=models.Q(mode__in=["REQUIRED", "AUTHORIZED_BYPASS"]),
                name="quotation_policy_fixed_mode",
            ),
        ]

    def __str__(self):
        return self.kind


class QuotationApprovalPolicyVersion(models.Model):
    policy = models.ForeignKey(
        QuotationApprovalPolicy, on_delete=models.PROTECT, related_name="versions"
    )
    version = models.PositiveIntegerField()
    mode = models.CharField(max_length=32, choices=QuotationApprovalPolicy.Mode.choices)
    sources = models.JSONField(default=dict)
    preview = models.JSONField(default=list)
    reason = models.CharField(max_length=1000)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["policy", "version"], name="quotation_policy_version_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(mode__in=["REQUIRED", "AUTHORIZED_BYPASS"]),
                name="quotation_policy_version_mode",
            ),
        ]

    def __str__(self):
        return f"{self.policy_id}:{self.version}"
