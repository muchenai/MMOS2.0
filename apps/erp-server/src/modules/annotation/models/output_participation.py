"""Observed output participation; deliberately independent of active assignments."""

from django.db import models


class ExternalSourceIdentity(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    logical_source_id = models.CharField(max_length=64)
    source_name = models.CharField(max_length=128)
    source_identity_key = models.CharField(max_length=64, null=True, blank=True)
    external_subject = models.ForeignKey("annotation.ExternalWorkSubject", on_delete=models.PROTECT)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = "external_source_identity"
        constraints = [
            models.UniqueConstraint(
                fields=["project", "logical_source_id", "source_identity_key"],
                name="external_source_identity_uq",
            )
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ProjectOutputParticipation(models.Model):
    class RelationReviewState(models.TextChoices):
        NORMAL = "NORMAL", "正常"
        HISTORICAL = "HISTORICAL", "历史关系"
        PENDING_REVIEW = "PENDING_REVIEW", "待核对"

    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    person = models.ForeignKey("hr.Person", null=True, blank=True, on_delete=models.PROTECT)
    external_subject = models.ForeignKey(
        "annotation.ExternalWorkSubject", null=True, blank=True, on_delete=models.PROTECT
    )
    logical_source_id = models.CharField(max_length=64)
    first_work_date = models.DateField()
    last_work_date = models.DateField()
    work_types = models.JSONField(default=list)
    relation_review_state = models.CharField(
        max_length=24,
        choices=RelationReviewState.choices,
        default=RelationReviewState.NORMAL,
    )
    first_job = models.ForeignKey(
        "annotation.ProjectOutputSyncJob", on_delete=models.PROTECT, related_name="+"
    )
    last_job = models.ForeignKey(
        "annotation.ProjectOutputSyncJob", on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "project_output_participation"
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(person__isnull=False, external_subject__isnull=True)
                    | models.Q(person__isnull=True, external_subject__isnull=False)
                ),
                name="output_participation_identity_ck",
            ),
            models.UniqueConstraint(
                fields=["project", "external_subject", "logical_source_id"],
                name="output_external_source_uq",
            ),
            models.UniqueConstraint(
                fields=["project", "person", "logical_source_id"],
                name="output_participation_source_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(last_work_date__gte=models.F("first_work_date")),
                name="output_participation_dates_ck",
            ),
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"
