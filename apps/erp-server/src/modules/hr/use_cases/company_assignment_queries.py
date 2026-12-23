"""任职只读 DTO。历史名称只取快照，选项按公司而非部门筛职位。"""

from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from erp_server.business import validated

from ..models import EmploymentAssignment, Person, PersonnelChange
from ..schemas import CompanyAssignmentOptionsInput
from .assignment_preview import (
    SCHEDULING_MANAGER_LOCK_REASON,
    is_direct_manager_locked_by_scheduling,
)

_DETAIL_SOURCE_LABELS = {
    "SCHEDULE_TRANSFER_SYNC": "正式换项联动",
    "SCHEDULE_REST_EXTRACT_SYNC": "实习生提取联动",
    "SCHEDULE_TRANSFER_BACKFILL_SYNC": "正式换项补办联动",
    "SCHEDULE_BASELINE_RECONCILE": "调配归属基线对齐",
    "MANUAL_ASSIGNMENT": "人事任职维护",
    "DIRECTORY_PERSON_IMPORT": "入职建档",
    "HISTORICAL_PERSON_IMPORT": "历史人员建档",
}
_CHANGE_TYPE_SOURCE_LABELS = {
    "POSITION_TRANSFER": "飞书岗位变动",
    "WORK_LOCATION_CHANGE": "工作地点变更",
    "HISTORICAL_ASSIGNMENT": "历史任职补录",
    "PROBATION_CONVERSION": "转正审批",
    "RESIGNATION": "离职审批",
}
_REASON_SOURCE_FALLBACKS = {
    "正式换项生效": "正式换项联动",
    "调休恢复": "实习生提取联动",
    "正式换项补办生效": "正式换项补办联动",
    "调配归属基线对齐": "调配归属基线对齐",
    "已核验飞书岗位变动审批": "飞书岗位变动",
    "已核验飞书工作地点变更审批": "工作地点变更",
}


def resolve_personnel_change_source(change: PersonnelChange | None) -> str | None:
    if change is None:
        return None
    details = change.details if isinstance(change.details, dict) else {}
    raw_source = details.get("source")
    if isinstance(raw_source, str) and raw_source in _DETAIL_SOURCE_LABELS:
        return _DETAIL_SOURCE_LABELS[raw_source]
    if change.change_type in _CHANGE_TYPE_SOURCE_LABELS:
        return _CHANGE_TYPE_SOURCE_LABELS[change.change_type]
    if change.assignment_id is not None and change.change_type is None:
        return "人事任职维护"
    return None


def resolve_assignment_change_source(
    assignment: EmploymentAssignment, change: PersonnelChange | None = None
) -> str:
    label = resolve_personnel_change_source(change)
    if label:
        return label
    reason = (assignment.change_reason or "").strip()
    if reason in _REASON_SOURCE_FALLBACKS:
        return _REASON_SOURCE_FALLBACKS[reason]
    return "入职建档"


def assignment_history(actor, person_id):
    from modules.iam.services import business_read_scope

    scope = business_read_scope(actor, "hr.view_assignment_history")
    get_object_or_404(Person.objects.filter(scope.people_filter()).only("person_id"), pk=person_id)
    fields = [
        "assignment_id",
        "company_id",
        "position_id",
        "manager_id",
        "effective_from",
        "effective_to",
        "status",
        "changed_by_id",
        "change_reason",
        "created_at",
        "company_name_snapshot",
        "department_name_snapshot",
        "position_name_snapshot",
        "manager_name_snapshot",
        "work_location_id",
        "work_location_name_snapshot",
        "source_change_id",
    ]
    rows = list(
        EmploymentAssignment.objects.filter(person_id=person_id, is_primary=True).order_by(
            "-assignment_id"
        )
    )
    assignment_ids = [row.pk for row in rows]
    source_ids = [row.source_change_id for row in rows if row.source_change_id]
    changes_by_id = {}
    changes_by_assignment = {}
    if assignment_ids or source_ids:
        for change in PersonnelChange.objects.filter(
            Q(pk__in=source_ids) | Q(assignment_id__in=assignment_ids)
        ).order_by("pk"):
            changes_by_id[change.pk] = change
            if change.assignment_id is not None and change.status == "APPLIED":
                changes_by_assignment.setdefault(change.assignment_id, change)
    return {
        "items": [
            {
                **{field: getattr(row, field) for field in fields},
                "department_id": row.organization_id,
                "change_source": resolve_assignment_change_source(
                    row,
                    changes_by_id.get(row.source_change_id) or changes_by_assignment.get(row.pk),
                ),
            }
            for row in rows
        ]
    }


def assignment_options(actor, person_id, *, search="", limit=50):
    from modules.iam.services import company_assignment_options_context, require_assignment_operator

    scope = require_assignment_operator(actor, person_id)
    data = validated(CompanyAssignmentOptionsInput, dict(search=search, limit=limit))
    person = get_object_or_404(Person.objects.select_related("manager"), pk=person_id)
    current = (
        EmploymentAssignment.objects.filter(
            person=person, is_primary=True, status="ACTIVE", effective_to__isnull=True
        )
        .select_related("manager")
        .order_by("-effective_from", "-pk")
        .first()
    )
    locked = bool(current is not None and is_direct_manager_locked_by_scheduling(person))
    current_manager_id = current.manager_id if current is not None else person.manager_id
    current_manager_name = None
    if current is not None:
        current_manager_name = (
            current.manager.name if current.manager is not None else current.manager_name_snapshot
        )
    elif person.manager is not None:
        current_manager_name = person.manager.name
    return {
        **company_assignment_options_context(
            person, data["search"], data["limit"], timezone.now(), scope=scope
        ),
        "assignment_version": person.assignment_version,
        "current_department_id": (
            current.organization_id if current is not None else person.organization_id
        ),
        "current_position_id": current.position_id if current is not None else person.position_id,
        "current_manager_id": current_manager_id,
        "current_manager_name": current_manager_name,
        "manager_locked": locked,
        "manager_lock_reason": SCHEDULING_MANAGER_LOCK_REASON if locked else None,
    }
