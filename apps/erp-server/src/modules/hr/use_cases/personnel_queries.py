"""Only structured HR receipts and historical records are facts; old JSON stays opaque."""

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from ..models import (
    EmploymentAssignment,
    Person,
    PersonLifecycleHistory,
    PersonnelChange,
    ProbationConversion,
)
from .approval_changes import PAST_EFFECTIVE_ERROR, SUPERSEDED_ERROR
from .company_assignment_queries import resolve_personnel_change_source
from .monthly_cost_labels import monthly_cost_label_edit_options
from .people_queries import directory_entries
from .person_dossier import person_benefits, person_dossier


def _person_projects(actor, person_id):
    from modules.annotation import services as annotation_services

    try:
        return annotation_services.person_project_associations(actor, person_id)
    except PermissionDenied:
        return []


def _feishu_source(actor, person_id):
    from modules.integration import services as integration_services

    return integration_services.personnel_source_snapshot(actor, person_id)


@sensitive_variables()
def person_detail(actor, person_id):
    from modules.annotation import services as annotation_services
    from modules.iam.services import business_read_scope

    scope = business_read_scope(actor, "hr.view_people")
    person = get_object_or_404(
        Person.objects.filter(scope.people_filter()).select_related(
            "company", "organization", "position", "work_location_ref", "manager"
        ),
        pk=person_id,
    )
    options = monthly_cost_label_edit_options(actor, person_id)
    return dict(
        **directory_entries([person])[0],
        monthly_cost_label_options=options,
        can_edit_monthly_cost_label=bool(options),
        job_level=person.job_level,
        workExperienceSummary=person.work_experience_summary or None,
        created_at=person.created_at,
        dossier=person_dossier(actor, person.pk),
        benefits=person_benefits(actor, person.pk),
        projects=_person_projects(actor, person.pk),
        project_manager_history=annotation_services.person_project_manager_history(actor, person),
        feishu_source=_feishu_source(actor, person.pk),
    )


def _changes(actor):
    from modules.iam.services import business_read_scope

    people = business_read_scope(actor, "hr.view_people")
    history = business_read_scope(actor, "hr.view_assignment_history")
    ids = Person.objects.filter(people.people_filter(), history.people_filter()).values("pk")
    return (
        PersonnelChange.objects.filter(person_id__in=ids)
        .filter(
            Q(
                change_type__in=[
                    "PROBATION_CONVERSION",
                    "RESIGNATION",
                    "POSITION_TRANSFER",
                    "WORK_LOCATION_CHANGE",
                ]
            )
            | Q(assignment__isnull=False, result_version__isnull=False)
        )
        .select_related("person", "assignment")
    )


def personnel_change_references(actor, source_event_ids):
    return list(
        _changes(actor)
        .filter(source_event_id__in=source_event_ids)
        .order_by("pk")
        .values("id", "source_event_id", "status")
    )


def personnel_change_status_projection(actor):
    """Public read-only queryset for approval display aggregation; never a write authority."""
    return _changes(actor).values("id", "status", "source_event_id")


def _entry(change, references):
    return dict(
        id=change.pk,
        person_id=change.person_id,
        employee_no=change.person.employee_no,
        person_name=change.person.name,
        change_type=change.change_type or "ASSIGNMENT",
        change_source=resolve_personnel_change_source(change),
        status=change.status,
        source_instance_code=references.get(change.source_event_id),
        effective_at=change.effective_at,
        applied_at=change.applied_at,
        created_at=change.created_at,
        result_version=change.result_version,
    )


def _approval_refs(actor, rows):
    from modules.integration.services import approval_display_references

    try:
        return approval_display_references(
            actor, [row.source_event_id for row in rows if row.source_event_id]
        )
    except PermissionDenied:
        return {}


def personnel_changes_page(
    actor, *, q="", offset=0, limit=50, person_id=None, change_type=None, status=None
):
    rows = _changes(actor)
    if person_id is not None:
        rows = rows.filter(person_id=person_id)
    q = q.strip()
    if q:
        rows = rows.filter(Q(person__name__icontains=q) | Q(person__employee_no__icontains=q))
    if change_type:
        rows = (
            rows.filter(change_type=change_type)
            if change_type != "ASSIGNMENT"
            else rows.filter(change_type__isnull=True)
        )
    if status:
        rows = rows.filter(status=status)
    count = rows.count()
    page = list(rows.order_by("-created_at", "-pk")[offset : offset + limit])
    refs = _approval_refs(actor, page)
    return {"count": count, "items": [_entry(row, refs) for row in page]}


def _summary(assignment=None):
    result = {
        key: None
        for key in [
            "company_id",
            "company_name",
            "department_id",
            "department_name",
            "position_id",
            "position_name",
            "manager_id",
            "manager_name",
            "work_location_id",
            "work_location_name",
            "employment_status",
            "probation_status",
            "conversion_date",
        ]
    }
    if assignment:
        result.update(
            company_id=assignment.company_id,
            company_name=assignment.company_name_snapshot,
            department_id=assignment.organization_id,
            department_name=assignment.department_name_snapshot,
            position_id=assignment.position_id,
            position_name=assignment.position_name_snapshot,
            manager_id=assignment.manager_id,
            manager_name=assignment.manager_name_snapshot,
            work_location_id=assignment.work_location_id,
            work_location_name=assignment.work_location_name_snapshot,
        )
    return result


def personnel_change_detail(actor, change_id):
    change = get_object_or_404(_changes(actor), pk=change_id)
    before, after = _summary(), _summary(change.assignment)
    if change.assignment:
        previous = (
            EmploymentAssignment.objects.filter(
                person_id=change.person_id,
                is_primary=True,
                effective_from__lte=change.assignment.effective_from,
                pk__lt=change.assignment_id,
            )
            .order_by("-effective_from", "-pk")
            .first()
        )
        same_assignment = change.status == "UNCHANGED" or change.change_type in {
            "RESIGNATION",
            "PROBATION_CONVERSION",
        }
        before = _summary(change.assignment if same_assignment else previous)
        if not same_assignment and previous is None and isinstance(change.details, dict):
            raw_before = change.details.get("before")
            if isinstance(raw_before, dict) and "manager_name" in raw_before:
                before = dict(after)
                before["manager_id"] = raw_before.get("manager_id")
                before["manager_name"] = raw_before.get("manager_name")
    elif change.status == "WAITING" and change.change_type != "HISTORICAL_ASSIGNMENT":
        today = timezone.localdate()
        current_assignment = (
            EmploymentAssignment.objects.filter(
                person_id=change.person_id,
                is_primary=True,
                effective_from__lte=today,
            )
            .filter(Q(effective_to__isnull=True) | Q(effective_to__gt=today))
            .order_by("-effective_from", "-pk")
            .first()
        )
        before = _summary(current_assignment)
        before["employment_status"] = change.person.employment_status
        before["probation_status"] = change.person.probation_status
        after = dict(before)
        if change.change_type == "RESIGNATION":
            after["employment_status"] = Person.EmploymentStatus.LEFT
        elif change.change_type == "PROBATION_CONVERSION":
            after["probation_status"] = Person.ProbationStatus.REGULAR
        elif change.change_type in {"POSITION_TRANSFER", "WORK_LOCATION_CHANGE"}:
            # 待生效异动的目标组织与地点以生效时为准，先清空待变字段避免误标为保持不变。
            after["department_id"] = None
            after["department_name"] = None
            after["position_id"] = None
            after["position_name"] = None
            after["work_location_id"] = None
            after["work_location_name"] = None
    lifecycle = (
        PersonLifecycleHistory.objects.filter(change=change, person_id=change.person_id)
        .order_by("-pk")
        .first()
    )
    if lifecycle:
        before["employment_status"] = lifecycle.before_employment_status
        after["employment_status"] = lifecycle.after_employment_status
        if (
            isinstance(lifecycle.details, dict)
            and lifecycle.details.get("probation_snapshot_version") == 1
        ):
            for label, summary in (("before", before), ("after", after)):
                snapshot = lifecycle.details.get(label)
                value = snapshot.get("probation_status") if isinstance(snapshot, dict) else None
                if value in Person.ProbationStatus.values:
                    summary["probation_status"] = value
    conversion = ProbationConversion.objects.filter(
        change=change,
        person_id=change.person_id,
        change__applied_at__isnull=False,
        change__status__in=["APPLIED", "COMPENSATION_REQUIRED"],
        status="APPLIED",
        conversion_date__isnull=False,
    ).first()
    if conversion:
        after["conversion_date"] = conversion.conversion_date
    details = change.details if isinstance(change.details, dict) else {}
    if change.change_type == "HISTORICAL_ASSIGNMENT":
        before = _summary(change.assignment if details.get("before") is not None else None)
        after = _summary(change.assignment)
        for phase, summary in (("before", before), ("after", after)):
            for key in ("department", "position", "work_location", "manager"):
                reference = (details.get(phase) or {}).get(key, {})
                summary[key + "_id"] = reference.get("id")
                summary[key + "_name"] = reference.get("name") or None
    late_kind = details.get("late_kind")
    reason = None
    if change.status not in {"APPLIED", "UNCHANGED"}:
        reason = "尚未生效，请核实业务处理状态"
        if change.error_code == PAST_EFFECTIVE_ERROR:
            reason = "获批生效日早于当前日期，需人事确认后放行"
        elif change.error_code == SUPERSEDED_ERROR:
            reason = "生效日之后已有新的任职记录，需人工核实后处理"
    return dict(
        **_entry(change, _approval_refs(actor, [change])),
        before=before,
        after=after,
        result_available=change.assignment_id is not None
        or lifecycle is not None
        or conversion is not None,
        unprocessed_reason=reason,
        late_kind=late_kind if late_kind in {"backfill", "runtime_late", "unknown"} else None,
        can_release=change.status == "REVIEW_REQUIRED"
        and change.error_code == PAST_EFFECTIVE_ERROR
        and change.approval_evidence_id is not None,
    )
