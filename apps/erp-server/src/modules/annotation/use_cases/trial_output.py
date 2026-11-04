"""Trial output prerequisites share the canonical validated source and project lock."""

from django.db import transaction
from django.utils import timezone

from ..models import ProjectWorkItem
from .output_binding import effective_output, output_work_evidence


def ensure_trial_output_work(trial):
    project = trial.project
    if project.flow_revision != 7 or project.status != "TRIAL" or trial.result:
        return
    return _ensure_work(project, "TRIAL_OUTPUT", f"trial-output:{trial.pk}")


def ensure_output_repair_work(project):
    if project.flow_revision == 7 and project.status == "WAITING_START":
        return _ensure_work(project, "OUTPUT_REPAIR", f"output-repair:{project.pk}")


def _ensure_work(project, kind, key):
    config = effective_output(project)
    item = ProjectWorkItem.objects.filter(source_key=key).first()
    if item is None and kind == "OUTPUT_REPAIR" and config:
        return
    if item is None:
        item = ProjectWorkItem.objects.create(
            project=project,
            kind=kind,
            source_key=key,
            assignee_id=project.pm_id,
            title="配置试标产出表" if kind == "TRIAL_OUTPUT" else "修复项目产出来源",
        )
    if item.status == "RETIRED":
        return item
    item.assignee_id = project.pm_id
    if config:
        item.completed_at = item.completed_at or timezone.now()
        item.status = "DONE"
        item.evidence = output_work_evidence(config)
    else:
        item.status = "OPEN"
        item.completed_at = None
        item.evidence = {}
    item.save(update_fields=["assignee", "status", "completed_at", "evidence"])
    return item


def binding_snapshot(config):
    return {
        **output_work_evidence(config),
        "kind": config.kind,
        "locator": config.locator,
        "file_id": config.file_id,
        "file_checksum": config.file_checksum,
        "sheet_name": config.sheet_name,
        "field_mapping": config.field_mapping,
    }


def trial_binding_capabilities(actor, trial, *, authorization=None):
    from .output_sources import output_allowed

    required = trial.project.flow_revision == 7
    bound = getattr(trial.project, "_output_bound", None)
    if bound is None:
        bound = bool(effective_output(trial.project))
    return {
        "output_binding_required": required,
        "output_binding_valid": bound,
        "can_configure_output": bool(
            actor and output_allowed(actor, trial.project, write=True, authorization=authorization)
        ),
    }


@transaction.atomic
def reconcile_trial_output_work(*, apply=False):
    from modules.organization.services import lock_structure_mutation

    from ..models import Project, ProjectTrial

    if apply:
        lock_structure_mutation()
    report = {"trials": [], "repair": [], "retire": [], "applied": apply}
    projects = Project.objects.filter(flow_revision=7)
    if apply:
        projects = projects.select_for_update()
    for project in projects.order_by("pk"):
        if project.status == "TRIAL":
            for trial in ProjectTrial.objects.filter(
                project=project, status="IN_PROGRESS", result=""
            ):
                report["trials"].append(trial.pk)
                if apply:
                    ensure_trial_output_work(trial)
        if project.status == "WAITING_START" and not effective_output(project):
            report["repair"].append(project.pk)
            if apply:
                ensure_output_repair_work(project)
        old = ProjectWorkItem.objects.filter(project=project, kind="STARTUP_OUTPUT", status="OPEN")
        report["retire"].extend(old.values_list("pk", flat=True))
        if apply:
            old.update(status="RETIRED")
    return report
