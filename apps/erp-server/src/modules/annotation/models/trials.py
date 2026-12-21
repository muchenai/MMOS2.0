"""试标当前状态与不可变结果版本。"""

from django.db import models


class TrialStatus(models.TextChoices):
    IN_PROGRESS = "IN_PROGRESS", "试标中"
    PENDING_PMO_CONFIRM = "PENDING_PMO_CONFIRM", "外因待确认"
    RETROSPECTIVE = "RETROSPECTIVE", "复盘中"
    SUCCEEDED = "SUCCEEDED", "试标成功"
    FAILED = "FAILED", "试标失败"


class TrialResult(models.TextChoices):
    SUCCESS = "SUCCESS", "成功"
    FAILURE = "FAILURE", "失败"


class ImmutableTrialResultRevisions(models.QuerySet):
    def update(self, **kwargs):
        raise ValueError("Trial result revisions are immutable")

    def delete(self):
        raise ValueError("Trial result revisions are immutable")


class FailureFacts(models.Model):
    # 旧记录为空。以首次失败登记时的规则为准，后续开关切换不改变在途决定。
    failure_flow = models.CharField(max_length=16, blank=True)
    failure_reason_code = models.CharField(max_length=48, blank=True)
    responsibility_code = models.CharField(max_length=32, blank=True)
    failure_category = models.CharField(max_length=32, blank=True)
    failure_description = models.TextField(blank=True)
    evidence_text = models.TextField(blank=True)
    evidence_url = models.URLField(max_length=2000, blank=True)
    confirmation_round = models.PositiveIntegerField(default=0)
    # 试标内唯一的首次有效失败修订号。后续补证、复盘和冲回均关联此号。
    failure_revision = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        abstract = True


class ProjectTrial(FailureFacts):
    id = models.BigAutoField(primary_key=True)
    # 保留历史骨架的 ACTIVE 默认值；新流程始终显式写 IN_PROGRESS。
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    project = models.OneToOneField(
        "annotation.Project",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="trial",
    )
    result = models.CharField(max_length=16, choices=TrialResult.choices, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    first_result_at = models.DateTimeField(null=True, blank=True)
    retrospective_completed_at = models.DateTimeField(null=True, blank=True)
    failure_reason = models.TextField(blank=True)
    responsibility = models.CharField(max_length=200, blank=True)
    retrospective_content = models.TextField(blank=True)
    lessons_learned = models.TextField(blank=True)
    improvement_actions = models.TextField(blank=True)
    material_url = models.URLField(max_length=2000, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "project_trial"
        permissions = [
            ("view_trial", "查看试标"),
            ("record_trial_result", "登记试标结果"),
            ("start_trial_retrospective", "启动试标复盘"),
            ("complete_trial_retrospective", "提交失败复盘"),
            ("correct_trial_result", "更正试标结果"),
            ("request_trial_recommendation", "申请人员推荐"),
            ("request_trial_secondment", "申请人员借调"),
            ("request_trial_recruitment", "申请人员招聘"),
        ]

    def __str__(self):
        return f"ProjectTrial:{self.pk}"


class ProjectTrialResultRevision(FailureFacts):
    action = models.CharField(max_length=32, blank=True)
    output_binding = models.JSONField(default=dict)
    id = models.BigAutoField(primary_key=True)
    trial = models.ForeignKey(
        ProjectTrial,
        on_delete=models.PROTECT,
        related_name="result_revisions",
    )
    revision = models.PositiveIntegerField()
    result = models.CharField(max_length=16, choices=TrialResult.choices)
    failure_reason = models.TextField(blank=True)
    responsibility = models.CharField(max_length=200, blank=True)
    lessons_learned = models.TextField(blank=True)
    improvement_actions = models.TextField(blank=True)
    material_url = models.URLField(max_length=2000, blank=True)
    is_correction = models.BooleanField(default=False)
    reason = models.TextField(blank=True)
    recorded_by = models.ForeignKey(
        "iam.User",
        on_delete=models.PROTECT,
        related_name="trial_result_revisions",
    )
    recorded_at = models.DateTimeField()
    objects = ImmutableTrialResultRevisions.as_manager()

    class Meta:
        db_table = "project_trial_result_revision"
        constraints = [
            models.UniqueConstraint(
                fields=["trial", "revision"],
                name="project_trial_result_revision_uq",
            )
        ]
        indexes = [models.Index(fields=["trial", "recorded_at"])]

    def __str__(self):
        return f"ProjectTrialResultRevision:{self.pk}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Trial result revisions are immutable")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Trial result revisions are immutable")
