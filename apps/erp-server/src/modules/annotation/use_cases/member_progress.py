"""Narrow, paginated progress data for assigned project members."""

from collections import defaultdict

from django.core.exceptions import PermissionDenied
from django.db.models import F, Max

from modules.hr import services as hr

from ..models import AcceptanceBatch, ProjectOutputFact
from .member_permissions import member_allows
from .output_effective_quantity import OutputAcceptanceScope
from .output_queries import summarize_output_rows
from .output_trial_scope import trial_output_filter


def member_progress(actor, project_id, section, *, offset=0, limit=20):
    from .access import project_for_actor

    project = project_for_actor(actor, project_id, include_members=True)
    if not member_allows(actor, project, section + "_read"):
        raise PermissionDenied
    if section == "recruitment":
        return hr.project_recruitment_progress(actor, project_id, offset=offset, limit=limit)
    if section == "acceptance":
        rows = AcceptanceBatch.objects.filter(project=project).order_by("-updated_at", "-pk")
        return {
            "count": rows.count(),
            "items": [
                {
                    "id": pk,
                    "label": number or f"第 {sequence} 批",
                    "status": status,
                    "updated_at": updated,
                }
                for pk, number, sequence, status, updated in rows.values_list(
                    "pk", "acceptance_no", "sequence", "status", "updated_at"
                )[offset : offset + limit]
            ],
        }
    rows = ProjectOutputFact.objects.filter(
        trial_output_filter(),
        project=project,
        logical_source_id=F("project__projectoutputconfiguration__logical_source_id"),
    )
    days = (
        rows.order_by()
        .values("work_date")
        .annotate(updated=Max("updated_at"))
        .order_by("-work_date")
    )
    page = list(days[offset : offset + limit])
    grouped = defaultdict(list)
    for row in rows.filter(work_date__in=[day["work_date"] for day in page]):
        grouped[row.work_date].append(row)
    scope = OutputAcceptanceScope([project_id])
    items = []
    for day in page:
        date = day["work_date"]
        summary = summarize_output_rows(project_id, grouped[date], acceptance_scope=scope)
        items.append(
            {
                "id": date.toordinal(),
                "label": date.isoformat(),
                "updated_at": day["updated"],
                "status": "NEEDS_REVIEW" if summary["error_code"] else "COLLECTED",
                "output_quantity": summary["totals"].get("output_quantity"),
                "effective_quantity": summary["totals"].get("effective_quantity"),
            }
        )
    return {"count": days.count(), "items": items}
