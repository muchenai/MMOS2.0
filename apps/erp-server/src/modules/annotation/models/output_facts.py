from uuid import uuid4

from django.db import models
from django.db.models import Q


class OutputJobStatus(models.TextChoices):
    QUEUED = "QUEUED"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    REJECTED = "REJECTED"
    CANCELED = "CANCELED"


class ProjectOutputSyncJob(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    actor = models.ForeignKey("iam.User", null=True, blank=True, on_delete=models.PROTECT)
    trigger = models.CharField(
        max_length=16,
        default="MANUAL",
        choices=[(s, s) for s in ("MANUAL", "BACKFILL", "SCHEDULED")],
    )
    status = models.CharField(
        max_length=24, choices=OutputJobStatus.choices, default=OutputJobStatus.QUEUED
    )
    date_from = models.DateField()
    date_to = models.DateField()
    source_version = models.PositiveIntegerField()
    logical_source_id = models.CharField(max_length=64)
    frozen_source = models.JSONField(default=dict)
    schema_attempts = models.JSONField(default=list, blank=True)
    diagnostics = models.JSONField(default=dict, blank=True)
    idempotency_key = models.UUIDField(default=uuid4, unique=True)
    request_intent = models.JSONField(default=dict)
    authority_mode = models.CharField(
        max_length=16,
        default="RECENT",
        choices=[(s, s) for s in ("RECENT", "BYPASS", "APPROVAL", "SYSTEM")],
    )
    dispatch_attempt = models.PositiveIntegerField(default=0)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    dispatch_status = models.CharField(max_length=16, default="PENDING")
    notification_status = models.CharField(max_length=16, default="PENDING")
    notification_attempt = models.PositiveIntegerField(default=0)
    notification_dispatched_at = models.DateTimeField(null=True, blank=True)
    attempt = models.PositiveIntegerField(default=0)
    lease_token = models.CharField(max_length=64, blank=True)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    processed_count = models.PositiveIntegerField(default=0)
    error_count = models.PositiveIntegerField(default=0)
    updated_count = models.PositiveIntegerField(default=0)
    deleted_count = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=64, blank=True)
    deletion_status = models.CharField(max_length=24, default="PENDING_VERIFICATION")
    deletion_evidence = models.JSONField(default=dict, blank=True)
    approval_instance = models.ForeignKey(
        "approval.ApprovalInstance", null=True, blank=True, on_delete=models.PROTECT
    )
    requested_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "project_output_sync_job"
        indexes = [
            models.Index(fields=["status", "finished_at"], name="out_job_state_finished_idx")
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["project"],
                condition=Q(status__in=["QUEUED", "PENDING_APPROVAL", "RUNNING"]),
                name="output_active_project_job_uq",
            ),
            models.CheckConstraint(
                condition=Q(date_to__gte=models.F("date_from")), name="output_job_date_range"
            ),
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ProjectOutputFact(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    logical_source_id = models.CharField(max_length=64)
    source_record_key = models.CharField(max_length=128)
    business_key = models.CharField(max_length=64)
    source_version = models.PositiveIntegerField()
    last_job = models.ForeignKey(ProjectOutputSyncJob, on_delete=models.PROTECT)
    person = models.ForeignKey("hr.Person", null=True, blank=True, on_delete=models.PROTECT)
    external_subject = models.ForeignKey(
        "annotation.ExternalWorkSubject", null=True, blank=True, on_delete=models.PROTECT
    )
    external_identity = models.ForeignKey(
        "annotation.ExternalSourceIdentity", null=True, blank=True, on_delete=models.PROTECT
    )
    person_key = models.CharField(max_length=64)
    employee_no = models.CharField(max_length=64, blank=True)
    person_name = models.CharField(max_length=128, blank=True)
    person_type = models.CharField(max_length=128, blank=True)
    person_type_snapshot = models.JSONField(default=dict)
    work_date = models.DateField()
    work_type = models.CharField(max_length=128, blank=True)
    subproject_identifier = models.CharField(max_length=128, blank=True)
    parent_record_key = models.CharField(max_length=128, blank=True)
    record_kind = models.CharField(max_length=16, default="DETAIL")
    confirmation_status = models.CharField(max_length=32, blank=True)
    raw_fields = models.JSONField(default=dict)
    missing_columns = models.JSONField(default=list)
    normalized_fields = models.JSONField(default=dict)
    attendance_hours = models.DecimalField(max_digits=24, decimal_places=6, null=True, blank=True)
    settlement_hours = models.DecimalField(max_digits=24, decimal_places=6, null=True, blank=True)
    target_quantity = models.DecimalField(max_digits=24, decimal_places=6, null=True, blank=True)
    output_quantity = models.DecimalField(max_digits=24, decimal_places=6, null=True, blank=True)
    effective_quantity = models.DecimalField(max_digits=24, decimal_places=6, null=True, blank=True)
    inspected_quantity = models.DecimalField(max_digits=24, decimal_places=6, null=True, blank=True)
    rework_quantity = models.DecimalField(max_digits=24, decimal_places=6, null=True, blank=True)
    accuracy = models.DecimalField(max_digits=24, decimal_places=6, null=True, blank=True)
    trial_cost = models.DecimalField(max_digits=24, decimal_places=6, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "project_output_fact"
        constraints = [
            models.UniqueConstraint(
                fields=["project", "logical_source_id", "source_record_key"],
                name="output_fact_source_record_uq",
            )
        ]
        indexes = [
            models.Index(
                fields=["project", "person_key", "-work_date"], name="output_person_date_idx"
            )
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class OutputWorkTypeCorrection(models.Model):
    """One reversible group. Keep its evidence even if a later sync replaces the facts."""

    batch_id = models.UUIDField(db_index=True)
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    changes = models.JSONField()
    links = models.JSONField()
    applied_state = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    reverted_at = models.DateTimeField(null=True, blank=True)
    reverted_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        db_table = "output_work_type_correction"

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ProjectOutputRevision(models.Model):
    fact = models.ForeignKey(ProjectOutputFact, on_delete=models.CASCADE, related_name="revisions")
    job = models.ForeignKey(ProjectOutputSyncJob, on_delete=models.PROTECT)
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "project_output_revision"

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ProjectOutputError(models.Model):
    job = models.ForeignKey(
        ProjectOutputSyncJob, on_delete=models.CASCADE, related_name="row_errors"
    )
    source_record_key = models.CharField(max_length=128, blank=True)
    row_index = models.PositiveIntegerField()
    code = models.CharField(max_length=64)
    diagnostic_detail = models.JSONField(default=dict, blank=True)
    raw_fields = models.JSONField(default=dict)
    missing_columns = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "project_output_error"
        constraints = [
            models.UniqueConstraint(fields=["job", "row_index"], name="output_error_job_row_uq")
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ProjectOutputDeletionLog(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    job = models.ForeignKey(ProjectOutputSyncJob, on_delete=models.PROTECT)
    actor = models.ForeignKey("iam.User", null=True, blank=True, on_delete=models.PROTECT)
    logical_source_id = models.CharField(max_length=64)
    source_version = models.PositiveIntegerField()
    count = models.PositiveIntegerField()
    reason = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "project_output_deletion_log"

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ProjectOutputNotice(models.Model):
    job = models.ForeignKey(ProjectOutputSyncJob, on_delete=models.PROTECT)
    recipient = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    summary = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "project_output_notice"
        constraints = [
            models.UniqueConstraint(
                fields=["job", "recipient"], name="output_notice_job_recipient_uq"
            )
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"
