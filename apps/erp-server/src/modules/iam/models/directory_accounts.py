"""独立账号开通的技术回执；不保存密码或替代人员主库。"""

from django.conf import settings
from django.db import models


class DirectoryAccountReceipt(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    mapping = models.ForeignKey("integration.FeishuPersonMapping", on_delete=models.PROTECT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    idempotency_key = models.CharField(max_length=128)
    request_digest = models.CharField(max_length=64)
    account_created = models.BooleanField(default=False)
    identity_created = models.BooleanField(default=False)
    link_created = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "directory_account_receipt"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="iam_directory_account_key_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    idempotency_key__regex=r"^\S+$", request_digest__regex=r"^[0-9a-f]{64}$"
                ),
                name="iam_directory_account_evidence_valid",
            ),
        ]

    def __str__(self):
        return f"DirectoryAccountReceipt:{self.pk}"
