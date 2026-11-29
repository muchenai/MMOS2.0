"""已验签事件经当前实例/通讯录读取后的最小证据，追加保存，不存原文。"""

from django.db import models


class ApprovalEvidence(models.Model):
    event = models.ForeignKey("integration.IntegrationInboxEvent", on_delete=models.PROTECT)
    person_mapping = models.ForeignKey("integration.FeishuPersonMapping", on_delete=models.PROTECT)
    mapping_version = models.PositiveIntegerField()
    authority = models.ForeignKey("iam.IntegrationAuthorityGrant", on_delete=models.PROTECT)
    authority_version = models.PositiveIntegerField()
    department_authority = models.ForeignKey(
        "iam.IntegrationAuthorityGrant",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="department_approval_evidence",
    )
    department_authority_version = models.PositiveIntegerField(null=True, blank=True)
    department_mapping = models.ForeignKey(
        "integration.ApprovalTargetMapping",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="department_evidence",
    )
    department_mapping_version = models.PositiveIntegerField(null=True, blank=True)
    position_mapping = models.ForeignKey(
        "integration.ApprovalTargetMapping",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="position_evidence",
    )
    position_mapping_version = models.PositiveIntegerField(null=True, blank=True)
    work_location_mapping = models.ForeignKey(
        "integration.ApprovalTargetMapping",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="work_location_evidence",
    )
    work_location_mapping_version = models.PositiveIntegerField(null=True, blank=True)
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    assignment_version = models.PositiveIntegerField()
    change_type = models.CharField(max_length=32)
    approval_status = models.CharField(max_length=16, default="APPROVED")
    reverted = models.BooleanField(default=False)
    subject_source = models.CharField(max_length=32)
    effective_at = models.DateTimeField()
    detail_digest = models.CharField(max_length=64)
    checked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "feishu_approval_evidence"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    change_type__in=[
                        "PROBATION_CONVERSION",
                        "RESIGNATION",
                        "POSITION_TRANSFER",
                        "WORK_LOCATION_CHANGE",
                        "PERSONAL_INFO_CHANGE",
                    ]
                ),
                name="approval_evidence_supported_type",
            ),
            models.CheckConstraint(
                condition=models.Q(subject_source__in=["FORM_CONTACT", "SELF_APPLICANT"]),
                name="approval_evidence_subject_source",
            ),
        ]

    def __str__(self):
        return f"ApprovalEvidence:{self.pk}"
