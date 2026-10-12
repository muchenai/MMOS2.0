"""确认凭证及执行证据；初始同意与 Worker 进度分离，不重复保存业务主库。"""

from django.conf import settings
from django.db import models


class DirectoryImportConfirmation(models.Model):
    batch = models.OneToOneField("integration.IntegrationSyncBatch", on_delete=models.PROTECT)
    config = models.ForeignKey("integration.FeishuSyncConfig", on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    request_key = models.CharField(max_length=128)
    request_digest = models.CharField(max_length=64)
    initial_preview_digest = models.CharField(max_length=64)
    initial_config_version = models.PositiveIntegerField()
    initial_authorization_revision = models.PositiveBigIntegerField()
    initial_master_digest = models.CharField(max_length=64)
    checkpoint_config_version = models.PositiveIntegerField()
    checkpoint_authorization_revision = models.PositiveBigIntegerField()
    checkpoint_master_digest = models.CharField(max_length=64)
    active = models.BooleanField(default=True)
    worker_token = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    enqueue_attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "directory_import_confirmation"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "request_key"], name="directory_confirm_key_uq"
            ),
            models.UniqueConstraint(
                fields=["config"],
                condition=models.Q(active=True),
                name="directory_active_import_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    request_key__regex=r"^\S+$",
                    request_digest__regex=r"^[0-9a-f]{64}$",
                    initial_preview_digest__regex=r"^[0-9a-f]{64}$",
                    initial_master_digest__regex=r"^[0-9a-f]{64}$",
                    checkpoint_master_digest__regex=r"^[0-9a-f]{64}$",
                    initial_config_version__gte=1,
                    checkpoint_config_version__gte=1,
                    enqueue_attempts__lte=4,
                ),
                name="directory_confirmation_evidence_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(worker_token__isnull=True, lease_until__isnull=True)
                | models.Q(worker_token__isnull=False, lease_until__isnull=False),
                name="directory_confirmation_lease_valid",
            ),
        ]

    def __str__(self):
        return f"DirectoryImportConfirmation:{self.pk}"


class DirectoryImportEntry(models.Model):
    confirmation = models.ForeignKey(
        DirectoryImportConfirmation, on_delete=models.PROTECT, related_name="entries"
    )
    item = models.OneToOneField("integration.IntegrationSyncItem", on_delete=models.PROTECT)
    approved_version = models.PositiveIntegerField()
    approved_digest = models.CharField(max_length=64)
    result_person = models.ForeignKey("hr.Person", null=True, on_delete=models.PROTECT)
    result_organization = models.ForeignKey(
        "organization.Organization", null=True, on_delete=models.PROTECT
    )
    result_position = models.ForeignKey(
        "organization.Position", null=True, on_delete=models.PROTECT
    )
    changed = models.BooleanField(default=False)
    completed_at = models.DateTimeField(null=True)

    class Meta:
        db_table = "directory_import_entry"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    approved_version__gte=1, approved_digest__regex=r"^[0-9a-f]{64}$"
                ),
                name="directory_entry_evidence_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    completed_at__isnull=True,
                    result_person__isnull=True,
                    result_organization__isnull=True,
                    result_position__isnull=True,
                    changed=False,
                )
                | (
                    models.Q(completed_at__isnull=False)
                    & (
                        models.Q(
                            result_person__isnull=False,
                            result_organization__isnull=True,
                            result_position__isnull=True,
                        )
                        | models.Q(
                            result_person__isnull=True,
                            result_organization__isnull=False,
                            result_position__isnull=True,
                        )
                        | models.Q(
                            result_person__isnull=True,
                            result_organization__isnull=True,
                            result_position__isnull=False,
                        )
                    )
                ),
                name="directory_entry_result_valid",
            ),
        ]

    def __str__(self):
        return f"DirectoryImportEntry:{self.pk}"
