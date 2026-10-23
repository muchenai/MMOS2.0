"""Calendar reminders create business work, never fake approval tasks or change project state."""

from datetime import timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone

from ..models import Project, ProjectWorkItem
from .project_output_activity import get_project_output_activity

BJ = ZoneInfo("Asia/Shanghai")


def finish_terminal_execution_reminders(project, *, history_id):
    """Called inside the terminal transition transaction with its project lock held."""
    now = timezone.now()
    for item in ProjectWorkItem.objects.filter(
        project=project,
        kind__in=["MONTHLY_MAINTENANCE", "OUTPUT_INACTIVITY"],
        status="OPEN",
    ):
        item.status = "DONE"
        item.completed_at = now
        item.evidence = {
            **item.evidence,
            "resolutions": [
                *item.evidence.get("resolutions", []),
                {"reason": "PROJECT_CLOSED", "status_history_id": history_id},
            ],
        }
        item.save(update_fields=["status", "completed_at", "evidence"])


def schedule_project_monthly_maintenance(*, now=None):
    now = (now or timezone.now()).astimezone(BJ)
    if now.weekday() != 4 or not 8 <= now.day <= 14 or now.hour != 10:
        return 0
    created = 0
    for project_id in Project.objects.filter(flow_revision__gte=7, status="OPERATING").values_list(
        "pk", flat=True
    ):
        with transaction.atomic():
            project = Project.objects.select_for_update().get(pk=project_id)
            if project.status != "OPERATING":
                continue
            _, new = ProjectWorkItem.objects.get_or_create(
                source_key=f"maintenance:{project.pk}:{now:%Y-%m}",
                defaults={
                    "project": project,
                    "kind": "MONTHLY_MAINTENANCE",
                    "assignee_id": project.pm_id,
                    "title": "确认本月项目状态",
                },
            )
            created += new
    return created


def schedule_project_inactivity_reminders(*, now=None):
    now = (now or timezone.now()).astimezone(BJ)
    created = 0
    for project_id in Project.objects.filter(flow_revision__gte=7, status="OPERATING").values_list(
        "pk", flat=True
    ):
        with transaction.atomic():
            project = Project.objects.select_for_update().get(pk=project_id)
            if project.status != "OPERATING":
                continue
            activity = get_project_output_activity(project.pk, now=now)
            last = activity["business_date"]
            basis = last or (
                project.first_started_at.astimezone(BJ).date() if project.first_started_at else None
            )
            # No invented first-start date for incomplete historical records.
            if not basis:
                continue
            key = f"inactivity:{project.pk}:{basis.isoformat()}"
            for previous in ProjectWorkItem.objects.filter(
                project=project, kind="OUTPUT_INACTIVITY", status="OPEN"
            ).exclude(source_key=key):
                previous.status = "DONE"
                previous.completed_at = now
                previous.evidence = {
                    **previous.evidence,
                    "resolutions": [
                        *previous.evidence.get("resolutions", []),
                        {
                            "reason": "NEW_VALID_OUTPUT" if last else "ACTIVITY_BASIS_CHANGED",
                            "business_date": last.isoformat() if last else None,
                            "fact_ids": activity["fact_ids"],
                        },
                    ],
                }
                previous.save(update_fields=["status", "completed_at", "evidence"])
            if now.date() - basis <= timedelta(days=7):
                continue
            evidence = {
                "basis_date": basis.isoformat(),
                "fact_ids": activity["fact_ids"],
                "basis_kind": "LATEST_VALID_OUTPUT" if last else "FIRST_START_FALLBACK",
                "error_code": activity["error_code"],
                "logical_source_id": activity["logical_source_id"],
            }
            title = (
                "未能确认近期有效产出，请核实来源及项目状态"
                if activity["error_code"]
                else "项目超过7天无有效产出，请核实状态"
            )
            item, new = ProjectWorkItem.objects.get_or_create(
                source_key=key,
                defaults={
                    "project": project,
                    "kind": "OUTPUT_INACTIVITY",
                    "assignee_id": project.pm_id,
                    "title": title,
                    "evidence": evidence,
                },
            )
            if not new:
                item.evidence = {**item.evidence, **evidence}
                item.title = title
                item.assignee_id = project.pm_id
                item.save(update_fields=["evidence", "title", "assignee"])
            if not new and item.status == "DONE":
                # Re-entering operation re-evaluates the same unresolved business gap.
                # Reuse the original item and retain why its earlier reminder stopped.
                item.status = "OPEN"
                item.completed_at = None
                item.assignee_id = project.pm_id
                item.save(update_fields=["status", "completed_at", "assignee"])
                created += 1
            created += new
    return created
