"""Durable incidents and independently versioned per-user acknowledgement."""

from django.db import models


class ReminderIncident(models.Model):
    key = models.CharField(max_length=240, unique=True)
    kind = models.CharField(max_length=40)
    project = models.ForeignKey("annotation.Project", null=True, on_delete=models.PROTECT)
    source_job = models.ForeignKey(
        "annotation.ProjectOutputSyncJob", null=True, on_delete=models.PROTECT
    )
    report = models.ForeignKey(
        "annotation.OperatingWeeklyReport", null=True, on_delete=models.PROTECT
    )
    title = models.CharField(max_length=100)
    reason = models.CharField(max_length=240)
    severity = models.CharField(max_length=16, default="error")
    first_occurred_at = models.DateTimeField()
    last_occurred_at = models.DateTimeField()
    resolved_at = models.DateTimeField(null=True)
    generation = models.PositiveIntegerField(default=1)
    evidence = models.JSONField(default=dict)

    class Meta:
        db_table = "annotation_reminder_incident"
        indexes = [
            models.Index(
                fields=["resolved_at", "-last_occurred_at"], name="reminder_status_time_idx"
            )
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ReminderRead(models.Model):
    incident = models.ForeignKey(ReminderIncident, on_delete=models.CASCADE)
    user = models.ForeignKey("iam.User", on_delete=models.CASCADE)
    generation = models.PositiveIntegerField()
    read_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "annotation_reminder_read"
        constraints = [
            models.UniqueConstraint(fields=["incident", "user"], name="reminder_user_read_uq")
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ReminderSweep(models.Model):
    """One locked checkpoint bounds each sweep without starving old mutable sources."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    job_cursor = models.PositiveBigIntegerField(default=0)
    report_cursor = models.PositiveBigIntegerField(default=0)
    job_highwater = models.PositiveBigIntegerField(default=0)
    report_highwater = models.PositiveBigIntegerField(default=0)
    cost_fact_cursor = models.PositiveBigIntegerField(default=0)
    cost_incident_cursor = models.PositiveBigIntegerField(default=0)

    class Meta:
        db_table = "annotation_reminder_sweep"

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"
