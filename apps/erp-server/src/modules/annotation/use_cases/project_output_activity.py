"""One activity predicate for reminders and recovery; business dates, never sync clocks."""

from datetime import date
from itertools import groupby
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone

from modules.audit.services import record_business_operation

from ..models import (
    Project,
    ProjectFlowEvent,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectStatusHistory,
    ProjectWorkItem,
)
from .access import project_snapshot
from .output_queries import summarize_output_rows
from .output_trial_scope import trial_output_filter

BJ = ZoneInfo("Asia/Shanghai")


def get_project_output_activity(project_id, *, now=None):
    today = (now or timezone.now()).astimezone(BJ).date()
    config = ProjectOutputConfiguration.objects.filter(project_id=project_id).first()
    result = {
        "business_date": None,
        "fact_ids": [],
        "facts": [],
        "logical_source_id": config.logical_source_id if config else "",
        "error_code": "",
    }
    if not config or not config.logical_source_id or config.source_status != "CONFIGURED":
        return result | {"error_code": "SOURCE_UNAVAILABLE"}
    rows = ProjectOutputFact.objects.filter(
        trial_output_filter(),
        project_id=project_id,
        logical_source_id=config.logical_source_id,
        work_date__lte=today,
    ).order_by("-work_date", "pk")
    for day, grouped in groupby(rows, key=lambda row: row.work_date):
        facts = list(grouped)
        summary = summarize_output_rows(project_id, facts, include_fact_ids=True)
        if summary["error_code"]:
            result["error_code"] = summary["error_code"]
            continue
        selected = set(summary["contributing_fact_ids"])
        valid = [
            row.pk
            for row in facts
            if row.pk in selected
            and (
                (row.output_quantity is not None and row.output_quantity > 0)
                or (row.effective_quantity is not None and row.effective_quantity > 0)
            )
        ]
        if valid:
            return result | {
                "business_date": day,
                "fact_ids": valid,
                "facts": [
                    {
                        "id": row.pk,
                        "source_record_key": row.source_record_key,
                        "job_id": row.last_job_id,
                        "output_quantity": str(row.output_quantity)
                        if row.output_quantity is not None
                        else None,
                        "effective_quantity": str(row.effective_quantity)
                        if row.effective_quantity is not None
                        else None,
                    }
                    for row in facts
                    if row.pk in valid
                ],
            }
    return result


@transaction.atomic
def restore_project_from_output(project_id, *, now=None):
    project = Project.objects.select_for_update().get(pk=project_id)
    if project.flow_revision < 7 or project.status not in {
        "PAUSED",
    }:
        return False
    from .stage_invoice_lifecycle import outstanding_stage_acceptances

    if outstanding_stage_acceptances(project).exists():
        return False
    maintenance = (
        ProjectFlowEvent.objects.filter(project=project, kind="MAINTENANCE").order_by("-id").first()
    )
    if not maintenance or maintenance.payload["to_status"] != project.status:
        return False
    activity = get_project_output_activity(project_id, now=now)
    if not activity["business_date"] or activity["business_date"] <= date.fromisoformat(
        maintenance.payload["business_date"]
    ):
        return False
    before = project_snapshot(project)
    previous = project.status
    project.status = "OPERATING"
    project.version += 1
    project.save(update_fields=["status", "version", "updated_at"])
    from ..services import sync_project_signing_work

    sync_project_signing_work(project)
    evidence = {
        **activity,
        "business_date": activity["business_date"].isoformat(),
        "maintenance_event_id": maintenance.pk,
    }
    ProjectStatusHistory.objects.create(
        project=project,
        from_status=previous,
        to_status="OPERATING",
        reason="维护后出现有效业务产出，自动恢复",
    )
    ProjectFlowEvent.objects.create(
        project=project,
        kind="OUTPUT_RECOVERY",
        source_key=f"output-recovery:{maintenance.pk}",
        status="COMPLETE",
        processed_at=now or timezone.now(),
        payload=evidence,
    )
    record_business_operation(
        actor=None,
        action="project.output_recovery",
        object_type="project",
        object_id=project.pk,
        before=before,
        after=project_snapshot(project) | {"evidence": evidence},
        reason="有效业务产出恢复",
    )
    for item in ProjectWorkItem.objects.filter(
        project=project, kind="OUTPUT_INACTIVITY", status="OPEN"
    ):
        item.status = "DONE"
        item.completed_at = now or timezone.now()
        item.evidence = {
            **item.evidence,
            "resolutions": [
                *item.evidence.get("resolutions", []),
                {
                    "reason": "NEW_VALID_OUTPUT",
                    "business_date": evidence["business_date"],
                    "fact_ids": evidence["fact_ids"],
                },
            ],
        }
        item.save(update_fields=["status", "completed_at", "evidence"])
    from .feishu_project_master_sync import schedule_project_feishu_master_sync

    schedule_project_feishu_master_sync(project.pk)
    return True


def enqueue_project_output_check(job):
    if job.project.flow_revision < 7 or job.status not in {"SUCCEEDED", "PARTIAL"}:
        return
    from .project_maintenance import enqueue_maintenance_event

    event, _ = ProjectFlowEvent.objects.get_or_create(
        source_key=f"output-check:{job.pk}",
        defaults={
            "project_id": job.project_id,
            "kind": "OUTPUT_CHECK",
            "payload": {"job_id": job.pk},
        },
    )
    enqueue_maintenance_event(event.pk)
