"""Revision7 submission facts and recoverable work; no synthetic approval tasks."""

from django.db import models


class ProjectStartupLink(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    kind = models.CharField(
        max_length=16, choices=[("MANAGEMENT", "项目管理表"), ("OUTPUT", "产出表")]
    )
    url = models.URLField(max_length=2000)
    submitted_by = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    submitted_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["project", "kind"], name="startup_project_kind_uq"),
            models.CheckConstraint(
                condition=models.Q(kind__in=["MANAGEMENT", "OUTPUT"]),
                name="startup_link_kind_valid",
            ),
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ProjectFlowCommand(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    operation = models.CharField(max_length=32)
    key = models.CharField(max_length=128)
    payload_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["project", "actor", "operation", "key"], name="project_flow_command_uq"
            )
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ProjectWorkItem(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    kind = models.CharField(max_length=32)
    source_key = models.CharField(max_length=160, unique=True)
    assignee = models.ForeignKey("hr.Person", null=True, blank=True, on_delete=models.PROTECT)
    is_deferred = models.BooleanField(default=False)
    audience = models.CharField(max_length=16, default="PM")
    title = models.CharField(max_length=200)
    status = models.CharField(max_length=16, default="OPEN")
    evidence = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["OPEN", "DONE", "RETIRED"]),
                name="project_work_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(audience__in=["PM", "PMO", "FINANCE"]),
                name="project_work_audience_valid",
            ),
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ProjectFlowEvent(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    actor = models.ForeignKey("iam.User", null=True, blank=True, on_delete=models.PROTECT)
    kind = models.CharField(max_length=32)
    source_key = models.CharField(max_length=160, unique=True)
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=16, default="PENDING")
    error_code = models.CharField(max_length=64, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["PENDING", "COMPLETE", "FAILED"]),
                name="project_flow_event_status_valid",
            )
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"
