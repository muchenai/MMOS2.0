import uuid

from django.conf import settings
from django.db import models


class ImmutableRecruitmentHistory(models.QuerySet):
    def update(self, **kwargs):
        raise ValueError("Recruitment history is immutable")

    def delete(self):
        raise ValueError("Recruitment history is immutable")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValueError("Recruitment history is immutable")


class RecruitmentRequest(models.Model):
    class Status(models.TextChoices):
        PENDING_REVIEW = "PENDING_REVIEW", "待审批"
        REJECTED = "REJECTED", "已驳回"
        PENDING_ASSIGNMENT = "PENDING_ASSIGNMENT", "待分配"
        ACTIVE = "ACTIVE", "进行中"
        ENDED = "ENDED", "已结束"

    applicant = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    applicant_person = models.ForeignKey(
        "hr.Person", on_delete=models.PROTECT, related_name="recruitment_requests"
    )
    department = models.ForeignKey("organization.Organization", on_delete=models.PROTECT)
    position = models.ForeignKey("organization.Position", on_delete=models.PROTECT)
    project = models.ForeignKey(
        "annotation.Project", on_delete=models.PROTECT, null=True, blank=True
    )
    trial = models.ForeignKey(
        "annotation.ProjectTrial",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="recruitment_requests",
    )
    ownership_type = models.CharField(max_length=16)
    ownership_id = models.PositiveBigIntegerField()
    source = models.CharField(max_length=16, default="RECRUITMENT")
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.PENDING_REVIEW)
    version = models.PositiveIntegerField(default=1)
    snapshot = models.JSONField(default=dict)
    headcount = models.PositiveIntegerField()
    deadline = models.DateField()
    idempotency_key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    rejection_reason = models.TextField(blank=True)
    hr_person = models.ForeignKey(
        "hr.Person",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_recruitment_requests",
    )
    hr_snapshot = models.JSONField(default=dict)
    assignment_version = models.PositiveIntegerField(default=0)
    assigned_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    end_reason = models.CharField(max_length=64, blank=True)
    previous_status = models.CharField(max_length=32, blank=True)
    external_record_id = models.CharField(max_length=128, null=True, blank=True, unique=True)
    external_number = models.CharField(max_length=128, blank=True)
    submitted_at = models.DateTimeField()
    latest_submitted_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["applicant", "idempotency_key"], name="recruitment_submit_key_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(headcount__gt=0), name="recruitment_positive_headcount"
            ),
        ]
        permissions = [
            ("view_recruitment_requests", "查看招聘提报"),
            ("submit_recruitment_request", "提交招聘提报"),
            ("review_recruitment_request", "审批招聘提报"),
            ("assign_recruitment_request", "分配招聘HR"),
            ("retry_recruitment_request", "重试招聘回写"),
        ]

    def __str__(self):
        return f"RecruitmentRequest:{self.pk}"


class RecruitmentRequestRevision(models.Model):
    request = models.ForeignKey(
        RecruitmentRequest, on_delete=models.PROTECT, related_name="revisions"
    )
    version = models.PositiveIntegerField()
    snapshot = models.JSONField()
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    submitted_at = models.DateTimeField()
    objects = ImmutableRecruitmentHistory.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["request", "version"], name="recruitment_revision_uq"),
            models.UniqueConstraint(
                fields=["request", "idempotency_key"], name="recruitment_revision_key_uq"
            ),
        ]

    def __str__(self):
        return f"RecruitmentRequestRevision:{self.request_id}:{self.version}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Recruitment revisions are immutable")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Recruitment revisions are immutable")


class RecruitmentRequestEvent(models.Model):
    request = models.ForeignKey(RecruitmentRequest, on_delete=models.PROTECT, related_name="events")
    action = models.CharField(max_length=32)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True
    )
    version = models.PositiveIntegerField()
    idempotency_key = models.CharField(max_length=128, null=True, blank=True)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    objects = ImmutableRecruitmentHistory.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["request", "actor", "idempotency_key"], name="recruitment_event_key_uq"
            )
        ]

    def __str__(self):
        return f"RecruitmentRequestEvent:{self.pk}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Recruitment events are immutable")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Recruitment events are immutable")


class RecruitmentAssignmentBatch(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    results = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="recruitment_batch_key_uq"
            )
        ]

    def __str__(self):
        return f"RecruitmentAssignmentBatch:{self.pk}"


class RecruitmentDelivery(models.Model):
    request = models.ForeignKey(
        RecruitmentRequest, on_delete=models.PROTECT, related_name="deliveries"
    )
    version = models.PositiveIntegerField()
    round = models.PositiveIntegerField(default=1)
    assignment_version = models.PositiveIntegerField()
    event_seq = models.PositiveBigIntegerField(default=0)
    operation = models.CharField(max_length=32)
    status = models.CharField(max_length=16, default="PENDING")
    client_token = models.UUIDField(default=uuid.uuid4, unique=True)
    payload = models.JSONField(default=dict)
    hr_snapshot = models.JSONField(default=dict)
    record_id = models.CharField(max_length=128, blank=True)
    external_comment_id = models.CharField(max_length=128, blank=True)
    error_code = models.CharField(max_length=128, blank=True)
    error_message = models.TextField(blank=True)
    attempt_count = models.PositiveIntegerField(default=0)
    recovery_attempts = models.PositiveIntegerField(default=0)
    authorized_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    responded_at = models.DateTimeField(null=True, blank=True)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    notification_status = models.CharField(max_length=16, default="PENDING")
    notification_attempts = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["request", "version", "assignment_version", "operation"],
                name="recruitment_delivery_intent_uq",
            )
        ]

    def __str__(self):
        return f"RecruitmentDelivery:{self.pk}"
