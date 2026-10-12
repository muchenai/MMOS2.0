"""单人导入命令回执；不是人员主库或登录授权，结果不随当前任职变化。"""

from django.conf import settings
from django.db import models


class DirectoryPersonImportReceipt(models.Model):
    id = models.BigAutoField(primary_key=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=128)
    request_digest = models.CharField(max_length=64)
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    assignment = models.ForeignKey("hr.EmploymentAssignment", on_delete=models.PROTECT)
    result_version = models.PositiveIntegerField()
    changed = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "hr_directory_person_import_receipt"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="hr_directory_import_request_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    result_version__gte=0,
                    idempotency_key__regex=r"^\S+$",
                    request_digest__regex=r"^[0-9a-f]{64}$",
                ),
                name="hr_directory_import_evidence_valid",
            ),
        ]

    def __str__(self):
        return f"DirectoryPersonImportReceipt:{self.pk}"
