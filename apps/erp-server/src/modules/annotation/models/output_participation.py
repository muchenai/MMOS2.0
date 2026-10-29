"""Observed output participation; deliberately independent of active assignments."""

from django.db import models


class ProjectOutputParticipation(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    logical_source_id = models.CharField(max_length=64)
    first_work_date = models.DateField()
    last_work_date = models.DateField()
    work_types = models.JSONField(default=list)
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
