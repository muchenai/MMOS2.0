"""Arrival checkout, immutable project periods and recoverable training effects."""

import uuid

from django.db import models
from django.db.models import Q
from django.utils import timezone


class ProjectTrainingPolicyRevision(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    version = models.PositiveIntegerField()
    days = models.PositiveBigIntegerField()
    effective_at = models.DateTimeField(default=timezone.now)
    changed_by = models.ForeignKey("iam.User", on_delete=models.PROTECT)

    class Meta:
        default_permissions = ()
        permissions = [("configure_project_training", "配置项目培训工作日天数")]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "version"], name="hr_training_policy_revision_uq"
            ),
            models.CheckConstraint(
                condition=Q(days__gte=1), name="hr_training_policy_days_positive"
            ),
        ]
        indexes = [
            models.Index(fields=["project", "effective_at"], name="hr_training_policy_at_idx")
        ]

    def __str__(self):
        return f"ProjectTrainingPolicyRevision:{self.pk}"


class TrainingCheckout(models.Model):
    class Intention(models.TextChoices):
        PARTICIPATE = "participate", "参与项目培训"
        DECLINE = "decline", "放弃培训"

    class MatchState(models.TextChoices):
        PENDING = "pending", "待核对"
        MATCHED = "matched", "已关联"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    identity_key = models.CharField(max_length=64, unique=True)
    identity_app_id = models.CharField(max_length=128)
    identity_tenant = models.CharField(max_length=128)
    identity_open_id = models.CharField(max_length=128)
    name = models.CharField(max_length=128)
    phone = models.CharField(max_length=64)
    training_location = models.CharField(max_length=64)
    intention = models.CharField(max_length=12, choices=Intention.choices)
    decline_reason = models.CharField(max_length=2000, blank=True)
    language = models.CharField(max_length=64, blank=True)
    submitted_at = models.DateTimeField(default=timezone.now, editable=False)
    business_date = models.DateField()
    match_state = models.CharField(
        max_length=12, choices=MatchState.choices, default=MatchState.PENDING
    )
    match_issue = models.CharField(max_length=64, blank=True)
    candidate = models.ForeignKey(
        "hr.Candidate", null=True, on_delete=models.PROTECT, related_name="training_checkouts"
    )
    resolved_by = models.ForeignKey("iam.User", null=True, on_delete=models.PROTECT)
    resolved_at = models.DateTimeField(null=True)
    resolution_reason = models.CharField(max_length=2000, blank=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        default_permissions = ()
        permissions = [("review_training_checkout", "核对新人签退匹配异常")]
        constraints = [
            models.UniqueConstraint(
                fields=["candidate"],
                condition=Q(match_state="matched", candidate__isnull=False),
                name="hr_training_checkout_candidate_uq",
            ),
            models.CheckConstraint(
                condition=~Q(intention="decline") | ~Q(decline_reason=""),
                name="hr_training_checkout_decline_reason",
            ),
            models.CheckConstraint(
                condition=Q(match_state="pending") | Q(candidate__isnull=False),
                name="hr_training_checkout_match_target",
            ),
        ]
        indexes = [
            models.Index(fields=["business_date", "match_state"], name="hr_checkout_day_state_idx")
        ]

    def __str__(self):
        return f"TrainingCheckout:{self.pk}"


class ProjectTrainingEnrollment(models.Model):
    class State(models.TextChoices):
        TRAINING = "training", "培训中"
        PASSED = "passed", "通过"
        ELIMINATED = "eliminated", "淘汰"

    candidate = models.OneToOneField(
        "hr.Candidate", on_delete=models.PROTECT, related_name="project_training"
    )
    checkout = models.OneToOneField(TrainingCheckout, on_delete=models.PROTECT)
    project = models.ForeignKey(
        "annotation.Project", null=True, blank=True, on_delete=models.PROTECT
    )
    department = models.ForeignKey(
        "organization.Organization",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="department_trainings",
    )
    policy_revision = models.ForeignKey(
        ProjectTrainingPolicyRevision, null=True, on_delete=models.PROTECT
    )
    company = models.ForeignKey("organization.Organization", null=True, on_delete=models.PROTECT)
    locked_days = models.PositiveBigIntegerField(default=3)
    started_on = models.DateField()
    deadline_on = models.DateField(null=True)
    calendar_issue = models.CharField(max_length=64, blank=True)
    state = models.CharField(max_length=12, choices=State.choices, default=State.TRAINING)
    assessment = models.JSONField(default=dict)
    assessed_by = models.ForeignKey("iam.User", null=True, on_delete=models.PROTECT)
    assessed_at = models.DateTimeField(null=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(locked_days__gte=1), name="hr_training_locked_days_positive"
            ),
            models.CheckConstraint(
                condition=Q(state="training")
                | Q(assessed_at__isnull=False, assessed_by__isnull=False),
                name="hr_training_assessment_actor",
            ),
            models.CheckConstraint(
                condition=(
                    Q(project__isnull=False, department__isnull=True)
                    | Q(project__isnull=True, department__isnull=False)
                ),
                name="hr_training_scope_xor",
            ),
        ]
        indexes = [
            models.Index(fields=["state", "deadline_on", "project"], name="hr_training_due_idx"),
            models.Index(
                fields=["state", "deadline_on", "department"], name="hr_training_dept_due_idx"
            ),
        ]

    def __str__(self):
        return f"ProjectTrainingEnrollment:{self.pk}"


class CandidateTrainingWriteback(models.Model):
    class State(models.TextChoices):
        PENDING = "pending", "待回写"
        RUNNING = "running", "回写中"
        BLOCKED = "blocked", "配置待核对"
        FAILED = "failed", "回写失败"
        SUCCEEDED = "succeeded", "已回写"
        SUPERSEDED = "superseded", "已有后续结论"

    candidate = models.ForeignKey(
        "hr.Candidate", on_delete=models.PROTECT, related_name="training_writebacks"
    )
    revision = models.PositiveIntegerField()
    source = models.CharField(max_length=64)
    record_id = models.CharField(max_length=128)
    values = models.JSONField()
    state = models.CharField(max_length=12, choices=State.choices, default=State.PENDING)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True)
    lease_token = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["candidate", "revision"], name="hr_training_writeback_version_uq"
            ),
            models.CheckConstraint(
                condition=Q(attempt_count__lte=4), name="hr_training_writeback_attempts"
            ),
        ]
        indexes = [
            models.Index(fields=["state", "next_attempt_at"], name="hr_training_writeback_due_idx")
        ]

    def __str__(self):
        return f"CandidateTrainingWriteback:{self.pk}"


class ProjectTrainingReminder(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    deadline_on = models.DateField()
    task = models.OneToOneField("approval.ApprovalTask", null=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["project", "deadline_on"], name="hr_training_reminder_group_uq"
            )
        ]

    def __str__(self):
        return f"ProjectTrainingReminder:{self.pk}"


class TrainingNotificationDelivery(models.Model):
    class Kind(models.TextChoices):
        RECRUITMENT = "recruitment", "未签退招聘跟进"
        ASSESSMENT = "assessment", "项目评定提醒"

    key = models.CharField(max_length=128, unique=True)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    business_date = models.DateField()
    reminder = models.OneToOneField(ProjectTrainingReminder, null=True, on_delete=models.PROTECT)
    state = models.CharField(max_length=12, default="pending")
    attempt_count = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True)
    lease_token = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    error_code = models.CharField(max_length=64, blank=True)
    message_id = models.CharField(max_length=128, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(attempt_count__lte=4), name="hr_training_notice_attempts"
            )
        ]

    def __str__(self):
        return f"TrainingNotificationDelivery:{self.pk}"


class ProjectTrainingReminderRead(models.Model):
    reminder = models.ForeignKey(ProjectTrainingReminder, on_delete=models.CASCADE)
    user = models.ForeignKey("iam.User", on_delete=models.CASCADE)
    read_at = models.DateTimeField(default=timezone.now)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["reminder", "user"], name="hr_training_reminder_read_uq"
            )
        ]

    def __str__(self):
        return f"ProjectTrainingReminderRead:{self.pk}"
