"""Project-owned signing requirement, current fact, and immutable revisions."""

from django.db import models

from .acceptance import ImmutableAcceptanceEvents


class ProjectSigning(models.Model):
    project = models.OneToOneField(
        "annotation.Project", on_delete=models.PROTECT, related_name="signing"
    )
    required = models.BooleanField()
    state = models.CharField(max_length=16, default="PENDING")
    version = models.PositiveIntegerField(default=1)
    aidp_project_id = models.CharField(max_length=200, blank=True)
    aidp_subproject_id = models.CharField(max_length=200, blank=True)
    signing_confirmed_at = models.DateTimeField(null=True, blank=True)
    signing_file = models.ForeignKey(
        "integration.FileObject", null=True, blank=True, on_delete=models.PROTECT
    )
    remarks = models.TextField(blank=True)
    source_quote = models.ForeignKey(
        "annotation.ProjectQuote", null=True, blank=True, on_delete=models.PROTECT
    )
    updated_by = models.ForeignKey("iam.User", null=True, blank=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "project_signing"
        permissions = [
            ("view_project_signing", "查看项目签单"),
            ("manage_project_signing", "维护项目签单"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    state__in=["CONFIRMED", "PENDING", "NOT_REQUIRED", "HISTORICAL"]
                ),
                name="project_signing_state_valid",
            ),
            models.CheckConstraint(
                condition=~models.Q(state="CONFIRMED")
                | models.Q(signing_confirmed_at__isnull=False, signing_file__isnull=False),
                name="project_signing_confirmed_material",
            ),
        ]

    def __str__(self):
        return f"ProjectSigning:{self.pk}"


class ProjectSigningRevision(models.Model):
    signing = models.ForeignKey(ProjectSigning, on_delete=models.PROTECT, related_name="revisions")
    version = models.PositiveIntegerField()
    action = models.CharField(max_length=16)
    actor = models.ForeignKey("iam.User", null=True, blank=True, on_delete=models.PROTECT)
    actor_name = models.CharField(max_length=200, blank=True)
    recorded_at = models.DateTimeField(auto_now_add=True)
    reason = models.TextField(blank=True)
    source_quote = models.ForeignKey(
        "annotation.ProjectQuote", null=True, blank=True, on_delete=models.PROTECT
    )
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(default=dict)
    idempotency_key = models.CharField(max_length=128, null=True, blank=True)
    payload_hash = models.CharField(max_length=64, blank=True)
    objects = ImmutableAcceptanceEvents.as_manager()

    class Meta:
        db_table = "project_signing_revision"
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["signing", "version"], name="project_signing_revision_uq"
            ),
            models.UniqueConstraint(
                fields=["signing", "actor", "idempotency_key"], name="project_signing_command_uq"
            ),
        ]

    def __str__(self):
        return f"ProjectSigningRevision:{self.pk}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Signing revisions are immutable")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Signing revisions are immutable")
