"""Durable, expiring person-link evidence; a preview never owns a live mapping."""

from django.conf import settings
from django.db import models


class PersonIdentityLinkBatch(models.Model):
    class Status(models.TextChoices):
        READING = "READING"
        READY = "READY"
        CONFIRMED = "CONFIRMED"
        RUNNING = "RUNNING"
        SUCCEEDED = "SUCCEEDED"
        PARTIAL = "PARTIAL"
        FAILED = "FAILED"
        EXPIRED = "EXPIRED"

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True
    )
    company = models.ForeignKey("organization.Organization", on_delete=models.PROTECT)
    profiles = models.JSONField(default=list)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.READING)
    version = models.PositiveIntegerField(default=1)
    expires_at = models.DateTimeField()
    idempotency_key = models.CharField(max_length=128)
    request_digest = models.CharField(max_length=64)
    authorization_revision = models.PositiveBigIntegerField(default=0)
    actor_auth_version = models.PositiveIntegerField(default=1)
    config_versions = models.JSONField(default=dict)
    execution_context = models.JSONField(default=dict)
    attempt = models.PositiveSmallIntegerField(default=0)
    lease_until = models.DateTimeField(null=True)
    lease_token = models.UUIDField(null=True)
    recovery_token = models.UUIDField(null=True)
    error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "person_identity_link_batch"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="person_link_batch_key_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(attempt__lte=4, version__gte=1),
                name="person_link_batch_attempt_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    status__in=[
                        "READING",
                        "READY",
                        "CONFIRMED",
                        "RUNNING",
                        "SUCCEEDED",
                        "PARTIAL",
                        "FAILED",
                        "EXPIRED",
                    ]
                ),
                name="person_link_batch_status_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(lease_token__isnull=True, lease_until__isnull=True)
                    | models.Q(lease_token__isnull=False, lease_until__isnull=False)
                ),
                name="person_link_batch_lease_valid",
            ),
        ]

    def __str__(self):
        return f"PersonIdentityLinkBatch:{self.pk}"


class PersonIdentityLinkItem(models.Model):
    class Classification(models.TextChoices):
        READY = "READY"
        UNCHANGED = "UNCHANGED"
        BLOCKED = "BLOCKED"

    class ExecutionStatus(models.TextChoices):
        PENDING = "PENDING"
        RUNNING = "RUNNING"
        APPLIED = "APPLIED"
        UNCHANGED = "UNCHANGED"
        FAILED = "FAILED"

    batch = models.ForeignKey(
        PersonIdentityLinkBatch, on_delete=models.PROTECT, related_name="items"
    )
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    old_value_digest = models.CharField(max_length=64)
    source_versions = models.JSONField(default=dict)
    profiles = models.JSONField(default=dict)
    classification = models.CharField(
        max_length=16, choices=Classification.choices, default="BLOCKED"
    )
    error_code = models.CharField(max_length=64, blank=True, default="READING")
    execution_status = models.CharField(
        max_length=16, choices=ExecutionStatus.choices, default="PENDING"
    )
    attempt = models.PositiveSmallIntegerField(default=0)
    lease_until = models.DateTimeField(null=True)
    lease_token = models.UUIDField(null=True)
    recovery_token = models.UUIDField(null=True)
    checked_at = models.DateTimeField(null=True)
    executed_at = models.DateTimeField(null=True)
    execution_receipt = models.JSONField(default=dict)
    display_refresh_status = models.CharField(max_length=32, default="NOT_REQUESTED")
    display_refresh_context = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "person_identity_link_item"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["batch", "person"], name="person_link_item_person_uq"),
            models.CheckConstraint(
                condition=models.Q(attempt__lte=4), name="person_link_item_attempt_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(classification__in=["READY", "UNCHANGED", "BLOCKED"]),
                name="person_link_item_class_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    execution_status__in=["PENDING", "RUNNING", "APPLIED", "UNCHANGED", "FAILED"]
                ),
                name="person_link_item_execution_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(lease_token__isnull=True, lease_until__isnull=True)
                    | models.Q(lease_token__isnull=False, lease_until__isnull=False)
                ),
                name="person_link_item_lease_valid",
            ),
        ]

    def __str__(self):
        return f"PersonIdentityLinkItem:{self.pk}"
