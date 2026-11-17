"""所属模块数据；历史 JSON 骨架仅保留存量结构，不代表业务实现完成。"""

from django.db import models


class RecruitmentDemand(models.Model):
    class DemandType(models.TextChoices):
        LEGACY = "LEGACY", "历史骨架"
        TRIAL = "TRIAL", "试标招聘"
        EXECUTION = "EXECUTION", "执行招聘"

    class DispatchStatus(models.TextChoices):
        PENDING = "PENDING", "待投递"
        SENDING = "SENDING", "投递中"
        SENT = "SENT", "已投递"
        FAILED = "FAILED", "投递失败"
        NOT_CONFIGURED = "NOT_CONFIGURED", "未配置"

    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    demand_type = models.CharField(
        max_length=16,
        choices=DemandType.choices,
        default=DemandType.LEGACY,
    )
    project = models.ForeignKey(
        "annotation.Project",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="recruitment_demands",
    )
    trial = models.ForeignKey(
        "annotation.ProjectTrial",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="recruitment_demands",
    )
    initiation_application = models.ForeignKey(
        "annotation.ProjectInitiationRequest",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="recruitment_demands",
    )
    requested_by = models.ForeignKey(
        "iam.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="trial_recruitment_demands",
    )
    headcount = models.PositiveIntegerField(null=True, blank=True)
    requirement_text = models.TextField(blank=True)
    dispatch_status = models.CharField(
        max_length=32,
        choices=DispatchStatus.choices,
        blank=True,
    )
    idempotency_key = models.CharField(max_length=128, null=True, blank=True)
    request_hash = models.CharField(max_length=64, blank=True)
    error_code = models.CharField(max_length=64, blank=True)
    external_provider = models.CharField(max_length=64, blank=True)
    external_request_id = models.CharField(max_length=128, blank=True)
    attempt_count = models.PositiveIntegerField(default=0)
    last_error_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "recruitment_demand"
        constraints = [
            models.UniqueConstraint(
                fields=["requested_by", "idempotency_key"],
                condition=models.Q(idempotency_key__isnull=False),
                name="recruitment_actor_key_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(demand_type="LEGACY")
                | (
                    models.Q(
                        demand_type="TRIAL",
                        project__isnull=False,
                        trial__isnull=False,
                        initiation_application__isnull=False,
                        requested_by__isnull=False,
                        headcount__gt=0,
                    )
                    & ~models.Q(requirement_text="")
                )
                | (
                    models.Q(
                        demand_type="EXECUTION",
                        project__isnull=False,
                        trial__isnull=True,
                        initiation_application__isnull=False,
                        requested_by__isnull=False,
                        headcount__gt=0,
                    )
                    & ~models.Q(requirement_text="")
                ),
                name="trial_recruitment_required_fields_ck",
            ),
            models.UniqueConstraint(
                fields=["external_provider", "external_request_id"],
                condition=~models.Q(external_provider="") & ~models.Q(external_request_id=""),
                name="trial_hire_external_req_uq",
            ),
        ]
        indexes = [
            models.Index(
                fields=["trial", "status", "created_at"],
                name="trial_recruitment_status_idx",
            ),
            models.Index(
                fields=["dispatch_status", "updated_at"],
                name="trial_recruit_dispatch_idx",
            ),
            models.Index(
                fields=["project", "demand_type", "created_at"],
                name="execution_recruitment_idx",
            ),
        ]

    def __str__(self):
        return f"RecruitmentDemand:{self.pk}"


class RecruitmentDemandPerson(models.Model):
    id = models.BigAutoField(primary_key=True)
    demand = models.ForeignKey(
        RecruitmentDemand,
        on_delete=models.PROTECT,
        related_name="confirmed_people",
    )
    person = models.ForeignKey(
        "hr.Person",
        on_delete=models.PROTECT,
        related_name="trial_recruitment_confirmations",
    )
    result_key = models.CharField(max_length=128)
    result_hash = models.CharField(max_length=64)
    confirmed_at = models.DateTimeField()

    class Meta:
        db_table = "recruitment_demand_person"
        constraints = [
            models.UniqueConstraint(
                fields=["demand", "person"],
                name="recruitment_demand_person_uq",
            ),
            models.UniqueConstraint(
                fields=["demand", "result_key"],
                name="recruitment_demand_result_key_uq",
            ),
        ]

    def __str__(self):
        return f"RecruitmentDemandPerson:{self.pk}"


class RecruitmentProfile(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "recruitment_profile"

    def __str__(self):
        return f"RecruitmentProfile:{self.pk}"


class Candidate(models.Model):
    id = models.BigAutoField(primary_key=True)
    source_key = models.CharField(max_length=255, null=True, blank=True, unique=True)
    training_project = models.ForeignKey(
        "annotation.Project", null=True, blank=True, on_delete=models.PROTECT
    )
    training_department = models.ForeignKey(
        "organization.Organization", null=True, blank=True, on_delete=models.PROTECT
    )
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "candidate"
        permissions = [
            ("correct_candidate_training", "更正候选人培训结果及补贴"),
            ("manage_candidate_training_scope", "管理候选人培训及归属"),
            ("view_onboarding_candidates", "查看候选人培训记录"),
            ("assess_onboarding_candidates", "评定候选人培训"),
            ("manage_onboarding_candidate_scope", "核对候选人及培训归属"),
            ("correct_onboarding_training", "更正培训结果及补贴"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(training_project__isnull=True)
                | models.Q(training_department__isnull=True),
                name="hr_candidate_training_single_scope",
            ),
        ]

    def __str__(self):
        return f"Candidate:{self.pk}"


class PendingOnboarding(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    # 由入职办理明确关联，历史 JSON 记录保持未关联。
    person = models.ForeignKey("hr.Person", null=True, blank=True, on_delete=models.PROTECT)
    work_location = models.ForeignKey(
        "organization.WorkLocation", null=True, blank=True, on_delete=models.PROTECT
    )
    work_location_version = models.PositiveIntegerField(default=0)
    next_contract_launch_at = models.DateTimeField(null=True, blank=True, db_index=True)
    work_location_applied_at = models.DateTimeField(null=True, blank=True, editable=False)
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "pending_onboarding"
        permissions = [
            ("view_onboarding_cases", "查看入职办理"),
            ("manage_onboarding_cases", "办理入职"),
        ]

    def __str__(self):
        return f"PendingOnboarding:{self.pk}"


class OnboardingMaterialReceipt(models.Model):
    class MatchStatus(models.TextChoices):
        PENDING = "PENDING", "待匹配"
        MATCHED = "MATCHED", "已匹配"
        REVIEW = "REVIEW", "待核对"

    source_submission_key = models.CharField(max_length=255, unique=True)
    recruitment_number = models.CharField(max_length=128, blank=True, db_index=True)
    candidate = models.ForeignKey("hr.Candidate", null=True, on_delete=models.PROTECT)
    onboarding = models.ForeignKey("hr.PendingOnboarding", null=True, on_delete=models.PROTECT)
    bound_person = models.ForeignKey(
        "hr.Person", null=True, on_delete=models.PROTECT, related_name="+"
    )
    match_status = models.CharField(max_length=16, choices=MatchStatus, default=MatchStatus.PENDING)
    match_issue = models.CharField(max_length=32, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"OnboardingMaterialReceipt:{self.pk}"


class OnboardingMaterialOfferSource(models.Model):
    source_key = models.CharField(max_length=255, unique=True)
    recruitment_number = models.CharField(max_length=128, blank=True, db_index=True)
    issuer = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    is_active = models.BooleanField(default=True)

    class Meta:
        permissions = [("issue_onboarding_material_links", "发放Offer入职资料链接")]

    def __str__(self):
        return f"OnboardingMaterialOfferSource:{self.pk}"


class OnboardingMaterialIntake(models.Model):
    candidate = models.ForeignKey("hr.Candidate", null=True, on_delete=models.PROTECT)
    offer_source = models.ForeignKey(
        OnboardingMaterialOfferSource, null=True, on_delete=models.PROTECT
    )
    recruitment_number = models.CharField(max_length=128)
    token_digest = models.CharField(max_length=64, unique=True)
    issued_by = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    expires_at = models.DateTimeField()
    receipt = models.OneToOneField(
        "hr.OnboardingMaterialReceipt", null=True, blank=True, on_delete=models.PROTECT
    )
    materials = models.JSONField(default=dict, blank=True)
    attachment_paths = models.JSONField(default=dict, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        permissions = [("review_onboarding_materials", "核对已提交的入职资料")]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(candidate__isnull=False, offer_source__isnull=True)
                    | models.Q(candidate__isnull=True, offer_source__isnull=False)
                ),
                name="hr_material_intake_one_source",
            )
        ]

    def __str__(self):
        return f"OnboardingMaterialIntake:{self.pk}"


class CandidateApplication(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "candidate_application"

    def __str__(self):
        return f"CandidateApplication:{self.pk}"


class InterviewRecord(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "interview_record"

    def __str__(self):
        return f"InterviewRecord:{self.pk}"


class CandidateSkillTag(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "candidate_skill_tag"

    def __str__(self):
        return f"CandidateSkillTag:{self.pk}"


class RecruitmentDemandProfile(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "recruitment_demand_profile"

    def __str__(self):
        return f"RecruitmentDemandProfile:{self.pk}"
