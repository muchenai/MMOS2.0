"""账号确认与逐项 IAM 回执关联；账号和人员导入分别留痕。"""

from django.conf import settings
from django.db import models


class DirectoryAccountConfirmation(models.Model):
    batch = models.ForeignKey("integration.IntegrationSyncBatch", on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    request_key = models.CharField(max_length=128)
    request_digest = models.CharField(max_length=64)
    preview_digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "directory_account_confirmation"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "request_key"], name="directory_account_confirm_key_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    request_key__regex=r"^\S+$",
                    request_digest__regex=r"^[0-9a-f]{64}$",
                    preview_digest__regex=r"^[0-9a-f]{64}$",
                ),
                name="directory_account_confirm_evidence_valid",
            ),
        ]

    def __str__(self):
        return f"DirectoryAccountConfirmation:{self.pk}"


class DirectoryAccountEntry(models.Model):
    confirmation = models.ForeignKey(
        DirectoryAccountConfirmation, on_delete=models.PROTECT, related_name="entries"
    )
    receipt = models.ForeignKey("iam.DirectoryAccountReceipt", on_delete=models.PROTECT)

    class Meta:
        db_table = "directory_account_entry"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["confirmation", "receipt"], name="directory_account_entry_uq"
            )
        ]

    def __str__(self):
        return f"DirectoryAccountEntry:{self.pk}"
