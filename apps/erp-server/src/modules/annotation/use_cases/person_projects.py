"""Read-only project associations for the HR person detail page."""

from django.db.models import Q
from django.utils import timezone

from modules.hr.models import Candidate, PendingOnboarding, Person

from ..models import ProjectMember, ProjectOutputParticipation, ProjectRoleAssignment
from ..project_status import TERMINAL_PROJECT_STATUSES
from .access import visible_projects


def _metadata_value(metadata, *keys):
    for key in keys:
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def person_project_associations(actor, person_id):
    person = (
        Person.objects.filter(pk=person_id)
        .select_related("position")
        .only("status", "employment_status", "employee_no", "name", "position_id")
        .first()
    )
    current_person = bool(
        person
        and person.status == "ACTIVE"
        and person.employment_status != Person.EmploymentStatus.LEFT
    )
    candidate_ids = []
    for row in PendingOnboarding.objects.filter(person_id=person_id).only("details"):
        try:
            candidate_ids.append(int(row.details.get("local_training_candidate_id")))
        except (TypeError, ValueError):
            continue
    training_candidates = list(
        Candidate.objects.filter(pk__in=candidate_ids, training_project__isnull=False).only(
            "pk", "details", "status", "training_project_id"
        )
    )
    output_project_ids = set(
        ProjectOutputParticipation.objects.filter(person_id=person_id).values_list(
            "project_id", flat=True
        )
    )
    candidate_project_ids = [row.training_project_id for row in training_candidates]
    projects = (
        visible_projects(actor)
        .filter(
            Q(pm_id=person_id)
            | Q(deputy_pm_id=person_id)
            | Q(mentor_pm_id=person_id)
            | Q(members__person_id=person_id)
            | Q(role_assignments__person_id=person_id)
            | Q(pk__in=output_project_ids)
            | Q(pk__in=candidate_project_ids)
        )
        .distinct()
    )
    candidates_by_project = {}
    for candidate in training_candidates:
        candidates_by_project.setdefault(candidate.training_project_id, []).append(candidate)
    rows = []
    for project in projects.select_related("pm", "requirement").order_by("project_id"):
        roles = []
        project_is_current = project.status not in TERMINAL_PROJECT_STATUSES
        has_current_role = False
        if project.pm_id == person_id:
            roles.append("项目负责人")
            has_current_role = project_is_current
        if project.deputy_pm_id == person_id:
            roles.append("代理 PM")
            has_current_role = project_is_current
        if project.mentor_pm_id == person_id:
            roles.append("带教 PM")
            has_current_role = project_is_current
        if (
            ProjectMember.objects.filter(
                project=project,
                person_id=person_id,
                status="ACTIVE",
            )
            .filter(Q(exited_at__isnull=True) | Q(exited_at__gt=timezone.now()))
            .exists()
        ):
            roles.append("项目成员")
            has_current_role = project_is_current
        if project.pk in output_project_ids:
            roles.append("产出同步")
        for candidate in candidates_by_project.get(project.pk, []):
            details = candidate.details if isinstance(candidate.details, dict) else {}
            training = details.get("local_training") or {}
            outcomes = {
                (training.get("day_1") or {}).get("outcome"),
                (training.get("day_2") or {}).get("outcome"),
            }
            roles.append("培训人员")
            has_current_role |= (
                project_is_current
                and candidate.status == "ACTIVE"
                and not details.get("training_terminated_at")
                and not outcomes.intersection({"eliminated", "reserve"})
            )
        project_roles = list(
            ProjectRoleAssignment.objects.filter(project=project, person_id=person_id).values_list(
                "role", flat=True
            )
        )
        roles.extend(project_roles)
        has_current_role |= project_is_current and bool(project_roles)
        metadata = (
            project.historical_import_metadata
            if isinstance(project.historical_import_metadata, dict)
            else {}
        )

        rows.append(
            {
                "project_id": project.pk,
                "project_code": project.project_code,
                "project_name": project.project_name,
                "project_status": project.status,
                "project_manager": project.pm.name if project.pm_id else None,
                "delivery_line": project.business_type or None,
                "delivery_line_auto": _metadata_value(
                    metadata, "delivery_line_auto", "delivery_line_automatic"
                )
                or (project.requirement.business_type if project.requirement_id else None)
                or None,
                "delivery_line_backup": _metadata_value(
                    metadata, "delivery_line_backup", "delivery_line_fallback"
                )
                or project.project_tag
                or None,
                "delivery_line_note": _metadata_value(
                    metadata, "delivery_line_note", "delivery_line_remark", "project_manager_note"
                )
                or project.remarks
                or None,
                "roles": sorted(set(roles)),
                "source": "项目关系",
                "membership_status": (
                    "CURRENT" if current_person and has_current_role else "HISTORICAL"
                ),
            }
        )
    return rows
