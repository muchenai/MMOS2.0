"""试标资源请求的本地事实；外部系统结果不得直接改项目状态。"""

from django.db import models


class RecommendationPool(models.TextChoices):
    IDLE = "IDLE", "空闲人员池"
    OTHER_PROJECT = "OTHER_PROJECT", "其他项目人员"


class RecommendationStatus(models.TextChoices):
    PENDING = "PENDING", "待发送"
    RUNNING = "RUNNING", "处理中"
    SUCCEEDED = "SUCCEEDED", "已完成"
    FAILED = "FAILED", "失败"
    NOT_CONFIGURED = "NOT_CONFIGURED", "未配置"


class ResourceDispatchStatus(models.TextChoices):
    PENDING = "PENDING", "待投递"
    SENDING = "SENDING", "投递中"
    SENT = "SENT", "已投递"
    FAILED = "FAILED", "投递失败"
    NOT_CONFIGURED = "NOT_CONFIGURED", "未配置"


class SecondmentStatus(models.TextChoices):
    PENDING = "PENDING", "待处理"
    APPROVED = "APPROVED", "已批准"
    REJECTED = "REJECTED", "已拒绝"
    WITHDRAWN = "WITHDRAWN", "已撤回"
    EXPIRED = "EXPIRED", "已过期"


class TrialRecommendationRequest(models.Model):
    id = models.BigAutoField(primary_key=True)
    trial = models.ForeignKey(
        "annotation.ProjectTrial",
        on_delete=models.PROTECT,
        related_name="recommendation_requests",
    )
    pool = models.CharField(max_length=32, choices=RecommendationPool.choices)
    status = models.CharField(max_length=32, choices=RecommendationStatus.choices)
    dispatch_status = models.CharField(
        max_length=32,
        choices=ResourceDispatchStatus.choices,
        default=ResourceDispatchStatus.NOT_CONFIGURED,
    )
    requested_by = models.ForeignKey(
        "iam.User",
        on_delete=models.PROTECT,
        related_name="trial_recommendation_requests",
    )
    idempotency_key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    result_key = models.CharField(max_length=128, blank=True)
    result_hash = models.CharField(max_length=64, blank=True)
    candidate_count = models.PositiveIntegerField(default=0)
    attempt_count = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=64, blank=True)
    external_provider = models.CharField(max_length=64, blank=True)
    external_request_id = models.CharField(max_length=128, blank=True)
    last_error_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "project_trial_recommendation_request"
        constraints = [
            models.UniqueConstraint(
                fields=["requested_by", "idempotency_key"],
                name="trial_recommendation_actor_key_uq",
            ),
            models.UniqueConstraint(
                fields=["external_provider", "external_request_id"],
                condition=~models.Q(external_provider="") & ~models.Q(external_request_id=""),
                name="trial_rec_external_req_uq",
            ),
        ]
        indexes = [
            models.Index(
                fields=["trial", "status", "created_at"],
                name="trial_req_status_time_idx",
            ),
            models.Index(
                fields=["dispatch_status", "updated_at"],
                name="trial_rec_dispatch_time_idx",
            ),
        ]

    def __str__(self):
        return f"TrialRecommendationRequest:{self.pk}"


class TrialResourceCandidate(models.Model):
    class Status(models.TextChoices):
        AVAILABLE = "AVAILABLE", "可选"
        EXPIRED = "EXPIRED", "已过期"

    id = models.BigAutoField(primary_key=True)
    recommendation_request = models.ForeignKey(
        TrialRecommendationRequest,
        on_delete=models.PROTECT,
        related_name="candidates",
    )
    person = models.ForeignKey(
        "hr.Person",
        on_delete=models.PROTECT,
        related_name="trial_resource_candidates",
    )
    source_pool = models.CharField(max_length=32, choices=RecommendationPool.choices)
    source_project = models.ForeignKey(
        "annotation.Project",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="trial_resource_candidates",
    )
    stable_subject_key = models.CharField(max_length=128)
    display_name_snapshot = models.CharField(max_length=128)
    employee_no_snapshot = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.AVAILABLE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "project_trial_resource_candidate"
        constraints = [
            models.UniqueConstraint(
                fields=["recommendation_request", "person"],
                name="trial_candidate_request_person_uq",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(source_pool=RecommendationPool.IDLE, source_project__isnull=True)
                    | models.Q(
                        source_pool=RecommendationPool.OTHER_PROJECT,
                        source_project__isnull=False,
                    )
                ),
                name="trial_candidate_source_ck",
            ),
        ]
        indexes = [
            models.Index(
                fields=["recommendation_request", "status"],
                name="trial_candidate_request_idx",
            )
        ]

    def __str__(self):
        return f"TrialResourceCandidate:{self.pk}"


class TrialSecondmentRequest(models.Model):
    id = models.BigAutoField(primary_key=True)
    trial = models.ForeignKey(
        "annotation.ProjectTrial",
        on_delete=models.PROTECT,
        related_name="secondment_requests",
    )
    candidate = models.ForeignKey(
        TrialResourceCandidate,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="secondment_requests",
    )
    recruitment_person = models.ForeignKey(
        "hr.RecruitmentDemandPerson",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="secondment_requests",
    )
    person = models.ForeignKey(
        "hr.Person",
        on_delete=models.PROTECT,
        related_name="trial_secondment_requests",
    )
    source_project = models.ForeignKey(
        "annotation.Project",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="outgoing_trial_secondment_requests",
    )
    requested_by = models.ForeignKey(
        "iam.User",
        on_delete=models.PROTECT,
        related_name="trial_secondment_requests",
    )
    idempotency_key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    status = models.CharField(
        max_length=16,
        choices=SecondmentStatus.choices,
        default=SecondmentStatus.PENDING,
    )
    dispatch_status = models.CharField(
        max_length=32,
        choices=ResourceDispatchStatus.choices,
        default=ResourceDispatchStatus.NOT_CONFIGURED,
    )
    external_provider = models.CharField(max_length=64, blank=True)
    external_request_id = models.CharField(max_length=128, blank=True)
    attempt_count = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=64, blank=True)
    last_error_at = models.DateTimeField(null=True, blank=True)
    result_key = models.CharField(max_length=128, blank=True)
    result_hash = models.CharField(max_length=64, blank=True)
    decision_reason = models.CharField(max_length=1000, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    project_member = models.OneToOneField(
        "annotation.ProjectMember",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="secondment_request",
    )
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "project_trial_secondment_request"
        constraints = [
            models.UniqueConstraint(
                fields=["requested_by", "idempotency_key"],
                name="trial_secondment_actor_key_uq",
            ),
            models.UniqueConstraint(
                fields=["trial", "person"],
                condition=models.Q(
                    status__in=[SecondmentStatus.PENDING, SecondmentStatus.APPROVED]
                ),
                name="trial_secondment_active_person_uq",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(candidate__isnull=False, recruitment_person__isnull=True)
                    | models.Q(candidate__isnull=True, recruitment_person__isnull=False)
                ),
                name="trial_secondment_one_source_ck",
            ),
            models.UniqueConstraint(
                fields=["external_provider", "external_request_id"],
                condition=~models.Q(external_provider="") & ~models.Q(external_request_id=""),
                name="trial_sec_external_req_uq",
            ),
        ]
        indexes = [
            models.Index(
                fields=["trial", "status", "created_at"],
                name="trial_secondment_status_idx",
            ),
            models.Index(
                fields=["dispatch_status", "updated_at"],
                name="trial_sec_dispatch_time_idx",
            ),
        ]

    def __str__(self):
        return f"TrialSecondmentRequest:{self.pk}"
