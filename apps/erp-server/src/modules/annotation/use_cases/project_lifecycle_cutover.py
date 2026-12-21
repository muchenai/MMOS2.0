"""Only backfill legacy paths evidenced by the original business records."""

from django.db import transaction
from django.db.models import Exists, OuterRef, Q

from ..models import Project, ProjectInitiationRequest, ProjectQuote, ProjectTrial


def reconcile_initiation_paths(*, apply=False):
    rows = (
        Project.objects.filter(requires_trial__isnull=True, quotation_timing="")
        .annotate(
            has_trial=Exists(ProjectTrial.objects.filter(project_id=OuterRef("pk"))),
            has_application=Exists(
                ProjectInitiationRequest.objects.filter(
                    project_id=OuterRef("pk"), status="APPROVED"
                )
            ),
            has_quote=Exists(
                ProjectQuote.objects.filter(project_id=OuterRef("pk"), status="SUCCEEDED")
            ),
            incompatible_source=Exists(
                ProjectQuote.objects.filter(project_id=OuterRef("pk")).filter(
                    Q(project__project_type="ORDINARY", source="SUBPROJECT")
                    | Q(project__project_type="SUBPROJECT", trial_result_revision__isnull=False)
                )
            ),
        )
        .order_by("pk")
    )
    report = {"eligible": [], "review": [], "updated": [], "in_flight": []}
    for pk in rows.values_list("pk", flat=True).iterator():
        with transaction.atomic():
            current = rows.select_for_update(of=("self",)) if apply else rows
            p = current.filter(pk=pk).first()
            if p is None:
                continue
            reason = ""
            trial = p.project_type == "ORDINARY"
            if p.is_legacy or p.project_origin != "NATIVE" or p.flow_revision != 7:
                reason = "历史来源需核对"
            elif not p.has_application or (trial and not p.requirement_id):
                reason = "缺少原立项凭据"
            elif trial != p.has_trial or p.incompatible_source:
                reason = "项目类型与试标或报价凭据不符"
            elif (
                p.status
                in {"WAITING_START", "OPERATING", "PAUSED", "STAGE_DELIVERED", "FINAL_DELIVERED"}
                and not p.has_quote
            ):
                reason = "缺少历史生效报价"
            entry = {"project_id": pk, "version": p.version, "status": p.status}
            if reason:
                report["review"].append({**entry, "reason": reason})
                continue
            values = {"requires_trial": trial, "quotation_timing": "BEFORE_START"}
            report["eligible"].append({**entry, **values})
            if apply:
                # Update only the previously absent choices. Do not replay transitions or signals.
                Project.objects.filter(pk=pk).update(**values)
                report["updated"].append(pk)
    report["in_flight"] = list(
        ProjectInitiationRequest.objects.filter(
            project_id=None,
            status__in=["SUBMITTED", "RETURNED", "EDITING", "WITHDRAWN"],
            initiation_source="",
        )
        .order_by("pk")
        .values("id", "status", "project_type", "version", "requirement_id")
    )
    return report
