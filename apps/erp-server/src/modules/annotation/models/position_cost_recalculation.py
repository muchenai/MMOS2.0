"""Durable normalized targets for position cost recalculation."""

from django.db import models


class PositionCostRecalculation(models.Model):
    change_id = models.UUIDField(unique=True)
    scope_digest = models.CharField(max_length=64)
    kind = models.CharField(max_length=16)
    status = models.CharField(max_length=16, default="PENDING")
    generation = models.PositiveIntegerField(default=1)
    error_code = models.CharField(max_length=64, blank=True)
    summary = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["change_id", "scope_digest"], name="position_cost_job_scope_uq"
            ),
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class PositionCostRecalculationTarget(models.Model):
    job = models.ForeignKey(
        PositionCostRecalculation, on_delete=models.PROTECT, related_name="targets"
    )
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    week_start = models.DateField()
    report = models.ForeignKey(
        "annotation.OperatingWeeklyReport", null=True, blank=True, on_delete=models.PROTECT
    )
    desired_version = models.PositiveIntegerField(null=True, blank=True)
    preview_status = models.CharField(max_length=16, blank=True)
    preview_result = models.JSONField(null=True, blank=True)
    work_item_reconciled = models.BooleanField(default=False)
    reconciliation_attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["job", "project", "week_start"], name="position_cost_target_week_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(week_start__week_day=6), name="position_cost_target_friday"
            ),
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"
