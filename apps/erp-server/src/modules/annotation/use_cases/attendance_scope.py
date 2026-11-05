"""Explicit effective-month responsibility configuration; no project ownership writes."""

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.hr.models import Person
from modules.organization.models import Organization
from modules.organization.services import lock_structure_mutation

from ..attendance_month_access import (
    MANAGE_SCOPE,
    RECONCILE,
    month_value,
    require_operation,
)
from ..attendance_month_queries import (
    duplicate_fingerprint,
    pagination,
    require_global_read,
    visible_effectives,
)
from ..models import AttendanceDuplicateReview, AttendanceMonth, AttendanceResponsibility, Project


def scope_result(row):
    delegates = list(row.pa_delegates.all())
    return dict(
        id=row.pk,
        owner_pm_id=row.owner_pm_id,
        owner_pm_name=row.owner_pm.name,
        project_id=row.project_id,
        department_id=row.department_id,
        target_name=row.project.project_name
        if row.project_id
        else row.department.organization_name,
        from_month=row.from_month.strftime("%Y-%m"),
        to_month=row.to_month.strftime("%Y-%m") if row.to_month else None,
        pa_delegate_ids=[p.pk for p in delegates],
        pa_delegate_names=[p.name for p in delegates],
        active=row.active,
        version=row.version,
    )


def scope_query():
    return AttendanceResponsibility.objects.select_related(
        "owner_pm", "project", "department"
    ).prefetch_related("pa_delegates")


def attendance_scopes(actor, params):
    require_operation(actor, MANAGE_SCOPE)
    offset, limit = pagination(params)
    query = scope_query().order_by("-pk")
    if params.get("owner_pm_id"):
        query = query.filter(owner_pm_id=params["owner_pm_id"])
    return dict(
        items=[scope_result(row) for row in query[offset : offset + limit]], total=query.count()
    )


def scope_options(actor, params):
    require_operation(actor, MANAGE_SCOPE)
    offset, limit = pagination(params)
    search = str(params.get("search", "")).strip()[:128]
    kind = params.get("kind")
    if kind == "PERSON":
        query = (
            Person.objects.filter(status="ACTIVE", person_type="INTERNAL")
            .exclude(employment_status="LEFT")
            .exclude(employee_no__isnull=True)
            .exclude(employee_no="")
        )
        query = query.filter(Q(name__icontains=search) | Q(employee_no__icontains=search))
        fields = ("name", "employee_no")
    elif kind == "PROJECT":
        query = Project.objects.filter(
            Q(project_name__icontains=search) | Q(project_code__icontains=search)
        )
        fields = ("project_name", "project_code")
    elif kind == "DEPARTMENT":
        query = Organization.objects.filter(status="ACTIVE", organization_type="DEPARTMENT").filter(
            Q(organization_name__icontains=search) | Q(organization_code__icontains=search)
        )
        fields = ("organization_name", "organization_code")
    else:
        raise HttpError(422, "范围对象类型无效")
    items = [
        dict(
            id=row.pk,
            name=getattr(row, fields[0]),
            code=getattr(row, fields[1]) or "",
            employee_no=getattr(row, "employee_no", "") or "",
        )
        for row in query.order_by("pk")[offset : offset + limit]
    ]
    return dict(items=items, total=query.count())


def scope_audit(row):
    result = scope_result(row)
    return {
        key: result[key]
        for key in (
            "owner_pm_id",
            "project_id",
            "department_id",
            "from_month",
            "to_month",
            "pa_delegate_ids",
            "active",
            "version",
        )
    }


@transaction.atomic
def save_attendance_scope(actor, data, scope_id=None):
    lock_structure_mutation()
    fresh = require_operation(actor, MANAGE_SCOPE)
    start = month_value(data["from_month"])
    end = month_value(data["to_month"]) if data.get("to_month") else None
    project_id, department_id = data.get("project_id"), data.get("department_id")
    if bool(project_id) == bool(department_id) or (end and end < start):
        raise HttpError(422, "请选择唯一归集对象及有效月份范围")
    ids = data.get("pa_delegate_ids", [])
    if len(set(ids)) != len(ids) or any(type(pk) is not int or pk <= 0 for pk in ids):
        raise HttpError(422, "PA 人员 ID 必须唯一且有效")
    # Serialize overlapping responsibility configurations using the stable owner.
    owner = get_object_or_404(Person.objects.select_for_update(), pk=data["owner_pm_id"])
    people = (
        Person.objects.filter(
            pk__in={owner.pk, *ids},
            person_type="INTERNAL",
            status="ACTIVE",
        )
        .exclude(employment_status="LEFT")
        .exclude(employee_no__isnull=True)
        .exclude(employee_no="")
    )
    if people.count() != len({owner.pk, *ids}):
        raise HttpError(422, "负责人和 PA 必须是有工号的在职内部人员")
    if project_id:
        get_object_or_404(Project, pk=project_id)
    else:
        get_object_or_404(
            Organization, pk=department_id, organization_type="DEPARTMENT", status="ACTIVE"
        )
    row = (
        get_object_or_404(AttendanceResponsibility.objects.select_for_update(), pk=scope_id)
        if scope_id
        else AttendanceResponsibility()
    )
    before = scope_audit(scope_query().get(pk=row.pk)) if row.pk else {}
    if row.pk and data.get("version") != row.version:
        raise HttpError(409, "责任范围已更新，请刷新后重试")
    if row.pk and row.owner_pm_id != owner.pk:
        raise HttpError(422, "已建范围不能更换归属 PM，请停用后新增")
    overlap = (
        AttendanceResponsibility.objects.filter(
            owner_pm=owner, project_id=project_id, department_id=department_id, active=True
        )
        .exclude(pk=row.pk)
        .filter(Q(to_month__isnull=True) | Q(to_month__gte=start))
    )
    if end:
        overlap = overlap.filter(from_month__lte=end)
    if data.get("active", True) and overlap.exists():
        raise HttpError(409, "同一对象的责任月份范围重叠")
    row.owner_pm, row.project_id, row.department_id = owner, project_id, department_id
    row.from_month, row.to_month, row.active = start, end, data.get("active", True)
    row.updated_by = fresh
    if row.pk:
        row.version += 1
    row.save()
    row.pa_delegates.set(ids)
    result = scope_query().get(pk=row.pk)
    record_business_operation(
        actor=fresh,
        action="attendance.scope_changed",
        object_type="attendance_scope",
        object_id=row.pk,
        before=before,
        after=scope_audit(result),
    )
    return scope_result(result)


@transaction.atomic
def reconcile_duplicate(actor, data):
    lock_structure_mutation()
    fresh = require_operation(actor, RECONCILE)
    require_global_read(actor)
    month = month_value(data["month"])
    # The shared structure gate precedes every row lock, matching project/PA writers.
    # This operation then locks month, effective keys, and its review record.
    month_ids = (
        visible_effectives(actor, month)
        .filter(person_id=data["person_id"], project_id=data["project_id"])
        .values("month_id")
    )
    list(AttendanceMonth.objects.select_for_update().filter(pk__in=month_ids).order_by("pk"))
    rows = list(
        visible_effectives(actor, month)
        .select_for_update()
        .filter(person_id=data["person_id"], project_id=data["project_id"])
        .order_by("pk")
    )
    fingerprint = duplicate_fingerprint(rows)
    if len({row.month_id for row in rows}) < 2 or fingerprint != data["fingerprint"]:
        raise HttpError(409, "有效明细已变化，请刷新疑似重复提示")
    if data["outcome"] not in {"NORMAL_SEGMENT", "NEEDS_CORRECTION"}:
        raise HttpError(422, "核对结论无效")
    review, _ = AttendanceDuplicateReview.objects.update_or_create(
        month=month,
        person_id=data["person_id"],
        project_id=data["project_id"],
        fingerprint=fingerprint,
        defaults=dict(actor=fresh, outcome=data["outcome"], note=data.get("note", "")),
    )
    record_business_operation(
        actor=fresh,
        action="attendance.duplicate_reconciled",
        object_type="attendance_duplicate_review",
        object_id=review.pk,
        after=dict(
            month=month.strftime("%Y-%m"),
            person_id=review.person_id,
            project_id=review.project_id,
            fingerprint=fingerprint,
            outcome=review.outcome,
        ),
    )
    first = rows[0]
    return dict(
        month=month.strftime("%Y-%m"),
        person_id=first.person_id,
        name=first.person.name,
        employee_no=first.person.employee_no or "",
        project_id=first.project_id,
        project_name=first.project.project_name,
        fingerprint=fingerprint,
        effective_ids=[row.pk for row in rows],
        versions=[row.version for row in rows],
        outcome=review.outcome,
        note=review.note,
    )
