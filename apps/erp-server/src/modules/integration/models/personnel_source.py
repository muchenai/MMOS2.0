from django.db import models


class FeishuPersonnelSourceSnapshot(models.Model):
    class State(models.TextChoices):
        AVAILABLE = "AVAILABLE", "已读取"
        FAILED = "FAILED", "读取失败"

    id = models.BigAutoField(primary_key=True)
    person = models.ForeignKey(
        "hr.Person", on_delete=models.PROTECT, related_name="feishu_personnel_source_snapshots"
    )
    source = models.CharField(max_length=64, default="FEISHU_PERSONNEL_MASTER")
    employee_no_snapshot = models.CharField(max_length=64)
    source_record_id = models.CharField(max_length=128, blank=True, default="")
    snapshot = models.JSONField(default=dict, blank=True)
    mapped_field_count = models.PositiveSmallIntegerField(default=0)
    mapping_digest = models.CharField(max_length=64, blank=True, default="")
    state = models.CharField(max_length=16, choices=State.choices, default=State.FAILED)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    failure_reason = models.CharField(max_length=128, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "feishu_personnel_source_snapshot"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["person", "source"], name="feishu_personnel_source_person_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(employee_no_snapshot__regex=r"^\S+$"),
                name="feishu_personnel_source_employee_no_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(mapped_field_count__gte=0),
                name="feishu_personnel_source_field_count_valid",
            ),
        ]
        indexes = [
            models.Index(
                fields=["source", "employee_no_snapshot"],
                name="fsp_source_emp_idx",
            ),
            models.Index(fields=["state", "last_attempt_at"], name="fsp_source_state_idx"),
        ]

    def __str__(self):
        return f"FeishuPersonnelSourceSnapshot:{self.pk}"


class PersonnelAttachmentArchive(models.Model):
    """Immutable attachment occurrence with independent, leased archival state."""

    class State(models.TextChoices):
        PENDING = "PENDING", "待归档"
        ARCHIVED = "ARCHIVED", "已归档"
        FAILED = "FAILED", "归档失败"

    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    employee_no = models.CharField(max_length=64)
    tenant_key = models.CharField(max_length=128)
    source_digest = models.CharField(max_length=64)
    source_record_id = models.CharField(max_length=128)
    field_name = models.CharField(max_length=128)
    field_id = models.CharField(max_length=128)
    version_key = models.CharField(max_length=64)
    fingerprint = models.CharField(max_length=64)
    # Bitable file token is used only while archiving and is cleared on success.
    file_token = models.CharField(max_length=128, blank=True)
    approval_event = models.ForeignKey(
        "integration.IntegrationInboxEvent", null=True, on_delete=models.PROTECT
    )
    account_fingerprint = models.CharField(max_length=64, blank=True)
    name = models.CharField(max_length=255)
    observed_at = models.DateTimeField()
    state = models.CharField(max_length=16, choices=State.choices, default=State.PENDING)
    storage_path = models.CharField(max_length=500, blank=True)
    content_digest = models.CharField(max_length=64, blank=True)
    error_code = models.CharField(max_length=64, blank=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True)
    fence = models.UUIDField(null=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["person", "version_key"], name="personnel_attachment_version_uq"
            ),
        ]
        indexes = [
            models.Index(fields=["state", "next_attempt_at"], name="personnel_attach_queue_idx")
        ]

    def __str__(self):
        return f"PersonnelAttachmentArchive:{self.pk}"
