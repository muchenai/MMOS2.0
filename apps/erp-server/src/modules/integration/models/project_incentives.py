"""Project application's approval source, durable work and private cached files."""

from django.db import models


class ProjectIncentiveSource(models.Model):
    company = models.ForeignKey("organization.Organization", on_delete=models.PROTECT)
    app_id = models.CharField(max_length=64)
    tenant_key = models.CharField(max_length=128)
    approval_code = models.CharField(max_length=128)
    generation = models.PositiveIntegerField(default=1)
    enabled = models.BooleanField(default=False)
    activated_at = models.DateTimeField(null=True, blank=True)
    poll_cursor = models.DateTimeField(null=True, blank=True)
    poll_end = models.DateTimeField(null=True, blank=True)
    poll_page_token = models.TextField(blank=True, default="")
    poll_token = models.UUIDField(null=True, blank=True)
    poll_lease_until = models.DateTimeField(null=True, blank=True)
    last_poll_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=80, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        permissions = [
            ("manage_project_incentive_sync", "配置项目专项激励同步"),
            ("retry_project_incentive_sync", "重试项目专项激励同步"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "app_id", "tenant_key", "approval_code"],
                name="incentive_source_identity_uq",
            ),
            models.UniqueConstraint(
                fields=["app_id", "tenant_key", "approval_code"],
                name="incentive_source_channel_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(enabled=False) | models.Q(activated_at__isnull=False),
                name="incentive_source_activation_ck",
            ),
        ]

    def __str__(self):
        return f"ProjectIncentiveSource:{self.pk}"


class ProjectIncentiveJob(models.Model):
    source = models.ForeignKey(ProjectIncentiveSource, on_delete=models.PROTECT)
    generation = models.PositiveIntegerField()
    instance_code = models.CharField(max_length=128)
    state = models.CharField(max_length=16, default="PENDING")
    source_status = models.CharField(max_length=16, blank=True, default="")
    attempt_count = models.PositiveSmallIntegerField(default=0)
    event_time = models.PositiveBigIntegerField(default=0)
    worker_token = models.UUIDField(null=True, blank=True)
    lease_until = models.DateTimeField(null=True, blank=True)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=80, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["source", "generation", "instance_code"], name="incentive_job_identity_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(attempt_count__lte=4), name="incentive_job_attempt_ck"
            ),
        ]
        indexes = [models.Index(fields=["state", "next_attempt_at"], name="incentive_job_due_idx")]

    def __str__(self):
        return f"ProjectIncentiveJob:{self.pk}"


class ProjectIncentiveReceipt(models.Model):
    source = models.ForeignKey(ProjectIncentiveSource, on_delete=models.PROTECT)
    generation = models.PositiveIntegerField()
    request_id = models.CharField(max_length=128)
    instance_code = models.CharField(max_length=128)
    payload_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["source", "generation", "request_id"], name="incentive_receipt_request_uq"
            )
        ]

    def __str__(self):
        return f"ProjectIncentiveReceipt:{self.pk}"


class ProjectIncentiveAttachment(models.Model):
    source = models.ForeignKey(ProjectIncentiveSource, on_delete=models.PROTECT)
    generation = models.PositiveIntegerField()
    instance_code = models.CharField(max_length=128)
    group = models.CharField(max_length=16)
    identity = models.CharField(max_length=64)
    name = models.CharField(max_length=255)
    size = models.PositiveBigIntegerField(null=True, blank=True)
    storage_key = models.CharField(max_length=512, blank=True, default="")
    storage_backend = models.CharField(
        max_length=16,
        default="LEGACY",
        choices=[("LEGACY", "LEGACY"), ("LOCAL", "LOCAL"), ("TOS", "TOS")],
    )
    storage_location = models.JSONField(default=dict, blank=True)
    checksum = models.CharField(max_length=64, blank=True, default="")
    status = models.CharField(max_length=16, default="PENDING")
    error_code = models.CharField(max_length=80, blank=True, default="")
    current = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["source", "generation", "instance_code", "group", "identity"],
                name="incentive_attachment_identity_uq",
            )
        ]

    def __str__(self):
        return f"ProjectIncentiveAttachment:{self.pk}"


class ProjectIncentiveBackfill(models.Model):
    source = models.ForeignKey(ProjectIncentiveSource, on_delete=models.PROTECT)
    generation = models.PositiveIntegerField()
    requested_by = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    cursor = models.DateTimeField()
    page_token = models.TextField(blank=True, default="")
    instance_codes = models.JSONField(default=list)
    state = models.CharField(max_length=16, default="PENDING")
    attempt_count = models.PositiveSmallIntegerField(default=0)
    worker_token = models.UUIDField(null=True, blank=True)
    lease_until = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=80, blank=True, default="")
    expires_at = models.DateTimeField()
    confirmed_at = models.DateTimeField(null=True, blank=True)
    confirm_request_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(attempt_count__lte=4), name="incentive_backfill_attempt_ck"
            )
        ]

    def __str__(self):
        return f"ProjectIncentiveBackfill:{self.pk}"
