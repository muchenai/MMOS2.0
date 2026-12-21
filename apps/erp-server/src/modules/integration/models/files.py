"""所属模块数据；历史 JSON 骨架仅保留存量结构，不代表业务实现完成。"""

from django.db import models


class FileObject(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    storage_key = models.CharField(max_length=1000, unique=True, null=True, blank=True)
    original_name = models.CharField(max_length=255, blank=True)
    content_type = models.CharField(max_length=100, blank=True)
    size = models.PositiveBigIntegerField(null=True, blank=True)
    checksum = models.CharField(max_length=64, blank=True)
    uploader = models.ForeignKey("iam.User", null=True, blank=True, on_delete=models.PROTECT)
    project = models.ForeignKey(
        "annotation.Project", null=True, blank=True, on_delete=models.PROTECT
    )
    purpose = models.CharField(max_length=32, blank=True)
    storage_backend = models.CharField(
        max_length=16,
        choices=[("LEGACY", "LEGACY"), ("LOCAL", "LOCAL"), ("TOS", "TOS")],
        default="LEGACY",
    )
    storage_location = models.JSONField(default=dict, blank=True)
    owner_kind = models.CharField(
        max_length=32,
        choices=[
            ("PROJECT", "PROJECT"),
            ("REQUIREMENT_STAGING", "需求暂存"),
            ("REQUIREMENT", "需求"),
            ("POSITION_COST_IMPORT", "POSITION_COST_IMPORT"),
            ("PAYROLL_SOCIAL_RECEIPT", "PAYROLL_SOCIAL_RECEIPT"),
        ],
        default="PROJECT",
    )
    owner_reference = models.CharField(max_length=64, blank=True)

    class Meta:
        db_table = "file_object"
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(status="READY")
                | (
                    models.Q(
                        storage_key__isnull=False,
                        uploader__isnull=False,
                        size__isnull=False,
                    )
                    & ~models.Q(storage_key="")
                    & ~models.Q(original_name="")
                    & ~models.Q(content_type="")
                    & ~models.Q(checksum="")
                    & ~models.Q(purpose="")
                    & (
                        models.Q(owner_kind="PROJECT", project__isnull=False)
                        | (
                            models.Q(
                                owner_kind__in=["REQUIREMENT_STAGING", "REQUIREMENT"],
                                project__isnull=True,
                                purpose="REQUIREMENT_ATTACHMENT",
                            )
                            & ~models.Q(owner_reference="")
                        )
                        | (
                            models.Q(
                                owner_kind="POSITION_COST_IMPORT",
                                project__isnull=True,
                                purpose__in=[
                                    "POSITION_COST_IMPORT_SOURCE",
                                    "POSITION_COST_IMPORT_CONTENT",
                                ],
                            )
                            & ~models.Q(owner_reference="")
                        )
                        | (
                            models.Q(
                                owner_kind="PAYROLL_SOCIAL_RECEIPT",
                                project__isnull=True,
                                purpose="SOCIAL_SECURITY_RECEIPT",
                            )
                            & ~models.Q(owner_reference="")
                        )
                    )
                ),
                name="file_ready_required_links",
            )
        ]

    def __str__(self):
        return f"FileObject:{self.pk}"


class BusinessAttachment(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "business_attachment"

    def __str__(self):
        return f"BusinessAttachment:{self.pk}"
