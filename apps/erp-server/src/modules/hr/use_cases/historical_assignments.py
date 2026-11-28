"""依据材料补录历史任职段，复用人事变动回执且不替换当前任职。"""

import hashlib
import json

from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam import services as iam
from modules.organization.models import Organization, Position, WorkLocation
from modules.organization.services import lock_structure_mutation

from ..historical_assignment_schemas import (
    HistoricalAssignmentInput,
    HistoricalAssignmentOptionQuery,
)
from ..models import EmploymentAssignment, Person, PersonnelChange

CHANGE_TYPE = "HISTORICAL_ASSIGNMENT"
REFERENCE_MODELS = {
    "department": Organization,
    "position": Position,
    "work_location": WorkLocation,
    "manager": Person,
}
REFERENCE_LABELS = {
    "department": "部门",
    "position": "岗位",
    "work_location": "工作地点",
    "manager": "直属经理",
}


def _person(actor, person_id, *, write=False):
    if write:
        iam.require_business_permission(actor, "hr.import_assignment_history")
    scope = iam.business_read_scope(
        actor, "hr.view_people" if write else "hr.view_assignment_history"
    )
    rows = Person.objects.filter(scope.people_filter())
    if write:
        rows = rows.select_for_update()
    return get_object_or_404(rows, pk=person_id)


def _projection(record):
    details = record.details
    return {
        "id": record.pk,
        "person_id": record.person_id,
        "assignment_id": record.assignment_id,
        "record_version": details["record_version"],
        **{
            key: details[key]
            for key in (
                "source_reference",
                "evidence_reference",
                "effective_from",
                "effective_to",
                "before",
                "after",
                "reason",
                "review_issues",
            )
        },
        "status": record.status,
        "updated_at": record.updated_at,
    }


def historical_assignments(actor, person_id):
    person = _person(actor, person_id)
    return {
        "assignment_version": person.assignment_version,
        "items": [
            _projection(row)
            for row in PersonnelChange.objects.filter(
                person=person, change_type=CHANGE_TYPE
            ).order_by("-pk")
        ],
    }


def historical_assignment_options(actor, person_id, *, kind, search=""):
    data = validated(HistoricalAssignmentOptionQuery, {"kind": kind, "search": search})
    kind, search = data["kind"], data["search"]
    iam.require_business_permission(actor, "hr.import_assignment_history")
    scope = iam.business_read_scope(actor, "hr.view_people")
    person = get_object_or_404(Person.objects.filter(scope.people_filter()), pk=person_id)
    model = REFERENCE_MODELS[kind]
    name_field = {"department": "organization_name", "position": "position_name"}.get(kind, "name")
    rows = model.objects.filter(**{name_field + "__icontains": search})
    if kind != "work_location":
        if not person.company_id:
            return []
        rows = rows.filter(company_id=person.company_id)
    if kind == "department":
        rows = rows.filter(organization_type="DEPARTMENT")
    if kind == "manager":
        rows = rows.filter(scope.people_filter()).exclude(pk=person.pk)
    return [
        {"id": row.pk, "name": getattr(row, name_field)}
        for row in rows.order_by(name_field, "pk")[:50]
    ]


def _review_issues(person, data, previous):
    issues = []
    starts, ends = data["effective_from"], data["effective_to"]
    today = timezone.localdate()
    if starts and ends and starts > ends:
        raise HttpError(422, "任职结束日期不能早于开始日期")
    if (starts and starts > today) or (ends and ends > today):
        raise HttpError(422, "历史任职日期不能晚于今天，未来变更请按审批办理")
    if starts is None:
        issues.append("任职开始日期缺失")
    if ends is None:
        issues.append("历史任职结束日期待核对")
    if not data["evidence_reference"].strip():
        issues.append("缺少可核实材料依据")
    if not person.company_id:
        issues.append("人员公司归属待核对")
    if (
        data["before"] is None
        and starts
        and EmploymentAssignment.objects.filter(
            person=person, is_primary=True, effective_from__lt=starts
        )
        .exclude(pk=previous.assignment_id if previous else None)
        .exists()
    ):
        issues.append("已有更早任职段，请核对首次任职依据")
    for phase in ("before", "after"):
        if data[phase] is None:
            continue
        for key, model in REFERENCE_MODELS.items():
            reference = data[phase][key]
            label = ("变动前" if phase == "before" else "变动后") + REFERENCE_LABELS[key]
            if not reference["name"].strip():
                issues.append(label + "当时名称缺失")
            if reference["id"] is None:
                issues.append(label + "关联待核对")
                continue
            resource = model.objects.filter(pk=reference["id"]).first()
            if resource is None:
                issues.append(label + "关联不存在")
            elif key != "work_location" and resource.company_id != person.company_id:
                issues.append(label + "公司归属不一致")
            elif key == "department" and resource.organization_type != "DEPARTMENT":
                issues.append(label + "须关联部门")
            elif key == "manager" and resource.pk == person.pk:
                issues.append(label + "不能为本人")
    if starts and ends:
        overlap = EmploymentAssignment.objects.filter(
            person=person, is_primary=True, effective_from__lte=ends
        ).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=starts))
        if previous and previous.assignment_id:
            overlap = overlap.exclude(pk=previous.assignment_id)
        if overlap.exists():
            issues.append("与已有任职期间重叠，需核对来源及日期")
    return issues


@transaction.atomic
def save_historical_assignment(actor, person_id, payload):
    lock_structure_mutation()
    person = _person(actor, person_id, write=True)
    data = validated(HistoricalAssignmentInput, payload)
    source = data["source_reference"].strip()
    key = "history:" + hashlib.sha256(source.encode()).hexdigest()
    record = (
        PersonnelChange.objects.select_for_update()
        .filter(person=person, idempotency_key=key)
        .first()
    )
    if (
        PersonnelChange.objects.filter(change_type=CHANGE_TYPE, idempotency_key=key)
        .exclude(person=person)
        .exists()
    ):
        raise HttpError(409, "同一历史来源已关联其他人员，请核对原材料")
    content = HistoricalAssignmentInput.model_validate(data).model_dump(
        mode="json", exclude={"expected_assignment_version", "expected_record_version"}
    )
    content["source_reference"] = source
    digest = hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
    if record and record.change_type != CHANGE_TYPE:
        raise HttpError(409, "历史来源已被其他办理记录使用")
    if record and record.details["record_version"] != data["expected_record_version"]:
        if record.request_digest == digest:
            return _projection(record)
        raise HttpError(409, "同一来源已有补录，请重新读取并核对当前版本")
    if record is None and data["expected_record_version"] is not None:
        raise HttpError(409, "原补录记录不存在，请刷新后重试")
    if person.assignment_version != data["expected_assignment_version"]:
        raise HttpError(409, "任职记录已变化，请刷新后核对")
    issues = _review_issues(person, data, record)
    if record and record.assignment_id and issues:
        raise HttpError(409, "已生效历史任职的更正存在缺项或冲突，原记录保留")
    before = _projection(record) if record else None
    record = record or PersonnelChange(person=person, change_type=CHANGE_TYPE, idempotency_key=key)
    record.details = {
        **content,
        "record_version": record.details.get("record_version", 0) + 1,
        "review_issues": issues,
        "actor_id": actor.pk,
    }
    record.status = "REVIEW_REQUIRED" if issues else "APPLIED"
    record.request_digest = digest
    record.result_version = person.assignment_version + 1
    record.save()
    if not issues:
        after = data["after"]
        values = {
            "company_id": person.company_id,
            "company_name_snapshot": person.company.organization_name,
            "organization_id": after["department"]["id"],
            "department_name_snapshot": after["department"]["name"],
            "position_id": after["position"]["id"],
            "position_name_snapshot": after["position"]["name"],
            "work_location_id": after["work_location"]["id"],
            "work_location_name_snapshot": after["work_location"]["name"],
            "manager_id": after["manager"]["id"],
            "manager_name_snapshot": after["manager"]["name"],
            "effective_from": data["effective_from"],
            "effective_to": data["effective_to"],
            "employment_type": "",
            "job_level": "",
            "status": "CLOSED",
            "source_change_id": record.pk,
            "changed_by": actor,
            "change_reason": data["reason"],
        }
        if record.assignment_id:
            EmploymentAssignment.objects.filter(pk=record.assignment_id).update(**values)
        else:
            record.assignment = EmploymentAssignment.objects.create(person=person, **values)
        record.applied_at = timezone.now()
        record.save(update_fields=["assignment", "applied_at", "updated_at"])
    Person.objects.filter(pk=person.pk).update(assignment_version=F("assignment_version") + 1)
    record_business_operation(
        actor=actor,
        action="assignment.history_saved",
        object_type="assignment_history",
        object_id=record.pk,
        before=before,
        after=_projection(record),
        reason=data["reason"],
    )
    return _projection(record)
