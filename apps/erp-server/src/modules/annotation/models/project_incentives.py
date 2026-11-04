"""Approved project incentive facts and append-only source/association revisions."""

from django.conf import settings
from django.db import models


class ProjectIncentivePlan(models.Model):
    source = models.ForeignKey("integration.ProjectIncentiveSource", on_delete=models.PROTECT)
    company = models.ForeignKey("organization.Organization", on_delete=models.PROTECT)
    app_id = models.CharField(max_length=128)
    tenant_key = models.CharField(max_length=128)
    approval_code = models.CharField(max_length=128)
    instance_code = models.CharField(max_length=128)
    generation = models.PositiveIntegerField()
    project = models.ForeignKey(
        "annotation.Project",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="incentive_plans",
    )
    source_project_name = models.CharField(max_length=200)
    serial_number = models.CharField(max_length=128, blank=True)
    execution_date = models.DateField()
    approved_at = models.DateTimeField(null=True, blank=True)
    applicant_name = models.CharField(max_length=200, blank=True)
    source_status = models.CharField(max_length=32)
    digest = models.CharField(max_length=64)
    is_current = models.BooleanField(default=True)
    association_status = models.CharField(max_length=32, default="UNMATCHED")
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        permissions = [
            ("view_project_incentive_plans", "查看项目专项激励方案"),
            ("view_project_incentive_sensitive_attachments", "查看专项激励敏感附件"),
            ("link_project_incentive_plans", "关联项目专项激励方案"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "app_id", "tenant_key", "approval_code", "instance_code"],
                name="project_incentive_identity_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(project__isnull=True) | models.Q(association_status="LINKED"),
                name="project_incentive_linked_status",
            ),
        ]

    def __str__(self):
        return f"ProjectIncentivePlan:{self.pk}"


class ProjectIncentiveRevision(models.Model):
    plan = models.ForeignKey(
        ProjectIncentivePlan, on_delete=models.PROTECT, related_name="revisions"
    )
    version = models.PositiveIntegerField()
    generation = models.PositiveIntegerField()
    source_status = models.CharField(max_length=32)
    source_project_name = models.CharField(max_length=200)
    digest = models.CharField(max_length=64)
    snapshot = models.JSONField(default=dict)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["plan", "version"], name="incentive_revision_version_uq"
            )
        ]

    def __str__(self):
        return f"ProjectIncentiveRevision:{self.pk}"


class ProjectIncentiveAssociation(models.Model):
    plan = models.ForeignKey(ProjectIncentivePlan, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    request_id = models.CharField(max_length=128)
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    input_version = models.PositiveIntegerField()
    result = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["plan", "actor", "request_id"], name="incentive_association_request_uq"
            )
        ]

    def __str__(self):
        return f"ProjectIncentiveAssociation:{self.pk}"
