"""Paginated, identity-based projections; only attendance_days is aggregated."""

import hashlib
import json
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied
from django.db.models import Count, Exists, F, OuterRef, Q, Subquery
from django.shortcuts import get_object_or_404

from modules.hr.models import EmploymentAssignment, Person
from modules.hr.services import current_employee_q
from modules.integration.services import attendance_source_columns

from .attendance_access import SUBMIT, VIEW
from .attendance_clock import SHANGHAI, attendance_now
from .attendance_month_access import (
    MANAGE_SCOPE,
    RECONCILE,
    VIEW_SUMMARY,
    authorized_targets,
    month_authorization,
    month_value,
    require_month_access,
    require_operation,
)
from .attendance_pm_tenure import (
    PmTenure,
    former_pm_candidates,
    former_pm_project_ids,
    recorded_pm_history,
)
from .attendance_queries import selectable_months
from .attendance_roster import roster_snapshot
from .models import (
    AttendanceDuplicateReview,
    AttendanceMonth,
    AttendanceMonthChange,
    AttendanceMonthEffective,
    AttendanceResponsibility,
    Project,
    ProjectRoleAssignment,
)


def pagination(params):
    offset, limit = params.get("offset", 0), params.get("limit", 20)
    from ninja.errors import HttpError

    if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页范围无效")
    return offset, limit


def month_capabilities(actor):
    _, scopes, person = month_authorization(actor)
    return dict(
        can_read=scopes.get(VIEW, "none") != "none",
        can_submit=scopes.get(SUBMIT, "none") != "none",
        can_manage_scope=scopes.get(MANAGE_SCOPE) == "all",
        can_view_summary=scopes.get(VIEW_SUMMARY) == "all" and scopes.get(VIEW) == "all",
        can_reconcile_duplicates=(
            scopes.get(RECONCILE) == "all"
            and scopes.get(VIEW_SUMMARY) == "all"
            and scopes.get(VIEW) == "all"
        ),
        default_owner_pm_id=person,
        selectable_months=selectable_months(),
        template_headers=attendance_source_columns(),
    )


def owner_ids(actor, month, *, submit=False):
    _, scopes, person = month_authorization(actor)
    scope = scopes.get(SUBMIT if submit else VIEW, "none")
    if scope == "none":
        raise PermissionDenied
    if not submit and scopes.get(VIEW_SUMMARY) == "all" and scope in {"all", "all_except_self"}:
        return (
            Person.objects.filter(
                Q(attendance_responsibilities__isnull=False)
                | Q(pk__in=Project.objects.values("pm_id"))
                | Q(pk__in=AttendanceMonth.objects.values("owner_pm_id"))
            )
            .values("pk")
            .distinct()
        )
    if scope not in {"all", "self"} or not person:
        return Person.objects.none().values("pk")
    pa_projects = ProjectRoleAssignment.objects.filter(person_id=person, role="PA").values(
        "project_id"
    )
    responsibilities = (
        AttendanceResponsibility.objects.filter(active=True, from_month__lte=month)
        .filter(Q(to_month__isnull=True) | Q(to_month__gte=month))
        .filter(Q(owner_pm_id=person) | Q(pa_delegates=person) | Q(project_id__in=pa_projects))
    )
    # 前任 PM：本人任期覆盖本月的项目，以及本人担任 PA、有任期记录的项目在本月的各任 PM。
    former_owners = {person} if former_pm_project_ids(person, month) else set()
    pa_with_history, _ = recorded_pm_history(pa_projects.values_list("project_id", flat=True))
    tenure = PmTenure(pa_with_history, month, month)
    for project_id in pa_with_history:
        former_owners |= tenure.managers(project_id, month)
    if submit and former_owners:
        # 与提交时的负责人校验一致：按 hr 统一在职口径排除已离职、停用、待入职或非内部人员。
        former_owners = set(
            Person.objects.filter(
                current_employee_q(allow_leaving=True), pk__in=former_owners
            ).values_list("pk", flat=True)
        )
    return (
        Person.objects.filter(
            Q(pk__in=Project.objects.filter(pm_id=person).values("pm_id"))
            | Q(pk__in=Project.objects.filter(pk__in=pa_projects).values("pm_id"))
            | Q(pk__in=responsibilities.values("owner_pm_id"))
            | Q(pk__in=former_owners)
        )
        .distinct()
        .values("pk")
    )


def month_owners(actor, params):
    month = month_value(params["month"])
    offset, limit = pagination(params)
    _, scopes, _ = month_authorization(actor)
    can_read = scopes.get(VIEW, "none") != "none"
    can_submit = scopes.get(SUBMIT, "none") != "none"
    if can_read and can_submit:
        ids = set(owner_ids(actor, month, submit=True).values_list("pk", flat=True))
        # 兼具查看与提报权限时，保留本月已有出勤记录的只读历史负责人（如已离职的前任 PM）。
        ids |= set(
            AttendanceMonth.objects.filter(
                month=month, owner_pm_id__in=owner_ids(actor, month, submit=False)
            ).values_list("owner_pm_id", flat=True)
        )
        query = Person.objects.filter(pk__in=ids).order_by("pk")
    else:
        query = Person.objects.filter(pk__in=owner_ids(actor, month, submit=can_submit)).order_by(
            "pk"
        )
    return dict(
        items=[
            dict(id=p.pk, name=p.name, employee_no=p.employee_no or "", code=p.employee_no or "")
            for p in query[offset : offset + limit]
        ],
        total=query.count(),
    )


def month_targets(actor, params):
    submit = month_authorization(actor)[1].get(SUBMIT, "none") != "none"
    _, _, targets = authorized_targets(actor, params["owner_pm_id"], params["month"], submit=submit)
    return dict(
        items=[
            dict(
                target_type=kind,
                target_id=pk,
                code=obj.project_code if kind == "PROJECT" else obj.organization_code,
                name=obj.project_name if kind == "PROJECT" else obj.organization_name,
            )
            for (kind, pk), obj in targets.items()
        ],
        total=len(targets),
    )


def month_roster(actor, params):
    month = month_value(params["month"])
    _, _, targets = authorized_targets(actor, params["owner_pm_id"], month, submit=True)
    key = (params["target_type"], params["target_id"])
    if key not in targets:
        raise PermissionDenied
    items = target_roster(key[0], targets[key], month, attendance_now())
    return dict(
        items=items,
        owner_pm_id=params["owner_pm_id"],
        month=month.strftime("%Y-%m"),
        target_type=key[0],
        target_id=key[1],
    )


def target_roster(target_kind, target, month, submitted_at):
    if target_kind == "PROJECT":
        items = roster_snapshot(target, submitted_at, month)
        for item in items:
            if not item["person_id"]:
                item.update(eligible=False, reason="unverified_external_identity")
    else:
        next_month = (
            month.replace(year=month.year + 1, month=1)
            if month.month == 12
            else month.replace(month=month.month + 1)
        )
        assignments = (
            EmploymentAssignment.objects.filter(
                effective_from__lt=next_month,
                effective_from__lte=submitted_at.astimezone(SHANGHAI).date(),
            )
            .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=month))
            .exclude(employment_type="PART_TIME")
        )
        if target.company_id:
            assignments = assignments.filter(
                Q(company_id=target.company_id)
                | Q(company__isnull=True, organization__company_id=target.company_id)
            )
        people = (
            Person.objects.filter(pk__in=assignments.values("person_id"), person_type="INTERNAL")
            .exclude(employee_no__isnull=True)
            .exclude(employee_no="")
            .order_by("pk")
        )
        items = [
            dict(
                person_id=p.pk,
                person_key=f"person:{p.pk}",
                employee_no=p.employee_no or "",
                name=p.name,
                roles=["DEPARTMENT"],
                eligible=bool(p.employee_no),
                reason="" if p.employee_no else "missing_employee_no",
            )
            for p in people
        ]
    return items


def visible_effectives(actor, month=None):
    _, scopes, person = month_authorization(actor)
    scope = scopes.get(VIEW, "none")
    query = AttendanceMonthEffective.objects.filter(is_removed=False)
    if month:
        query = query.filter(month__month=month)
    if scope == "none":
        raise PermissionDenied
    if scopes.get(VIEW_SUMMARY) == "all" and scope == "all":
        return query
    if scope not in {"all", "self"} or not person:
        return query.none()
    pa_projects = ProjectRoleAssignment.objects.filter(person_id=person, role="PA").values(
        "project_id"
    )
    return _responsible_effectives(query, pa_projects, person=person)


def _responsible_effectives(query, project_ids, *, person=None):
    """Apply current responsibility and recorded monthly tenure before aggregating."""
    responsibility = (
        AttendanceResponsibility.objects.filter(
            owner_pm_id=OuterRef("month__owner_pm_id"),
            active=True,
            from_month__lte=OuterRef("month__month"),
        )
        .filter(Q(to_month__isnull=True) | Q(to_month__gte=OuterRef("month__month")))
        .filter(
            Q(project_id=OuterRef("project_id"), project__isnull=False)
            | Q(department_id=OuterRef("department_id"), department__isnull=False)
        )
    )
    assignment = Q(project_id__in=project_ids)
    query = query.alias(_responsible=Exists(responsibility))
    visible = assignment
    if person is not None:
        assignment |= Q(month__owner_pm_id=person)
        query = query.alias(_delegated=Exists(responsibility.filter(pa_delegates=person)))
        visible = assignment | Q(_delegated=True)
    former_pm = _former_pm_effectives(query, assignment)
    return query.filter(
        Q(project__pm_id=F("month__owner_pm_id")) | Q(_responsible=True) | former_pm
    ).filter(visible)


def _former_pm_effectives(query, assignment):
    """前任 PM 的记录仅在其任期覆盖的月份内对已获权的读者可见。"""
    triples = set(
        query.filter(project__isnull=False)
        .filter(Q(project__pm_id__isnull=True) | ~Q(project__pm_id=F("month__owner_pm_id")))
        .filter(assignment)
        .values_list("month__owner_pm_id", "project_id", "month__month")
        .distinct()
    )
    allowed = Q(pk__in=[])
    if not triples:
        return allowed
    months = [month for _, _, month in triples]
    tenure = PmTenure({project_id for _, project_id, _ in triples}, min(months), max(months))
    for owner_id, project_id, month in sorted(triples):
        if tenure.held(project_id, owner_id, month):
            allowed |= Q(month__owner_pm_id=owner_id, project_id=project_id, month__month=month)
    return allowed


def totals(rows):
    sums = {"project_days": Decimal(0), "department_days": Decimal(0)}
    known = dict.fromkeys(sums, 0)
    missing = 0
    for row in rows:
        key = "project_days" if row.project_id else "department_days"
        try:
            value = Decimal(str(row.values.get("attendance_days")))
            if not value.is_finite():
                raise InvalidOperation
        except (InvalidOperation, ValueError):
            missing += 1
            continue
        sums[key] += value
        known[key] += 1
    return {
        **{key: str(value) if known[key] else None for key, value in sums.items()},
        "total_days": str(sum(sums.values())) if sum(known.values()) else None,
        "missing_count": missing,
    }


def project_member_attendance(actor, project_id, month, *, offset=0, limit=20):
    """A project grant never opens the PM's whole month, source rows or submission rights."""
    from .use_cases.access import project_for_actor
    from .use_cases.project_read_authorization import ProjectReadAuthorization

    auth = ProjectReadAuthorization(actor)
    project = project_for_actor(actor, project_id, include_members=True, authorization=auth)
    if "monthly_attendance_read" not in auth.member_permissions_for_project(actor, project_id):
        raise PermissionDenied
    offset, limit = pagination({"offset": offset, "limit": limit})
    query = AttendanceMonthEffective.objects.filter(
        project=project, month__month=month_value(month), is_removed=False
    )
    rows = _responsible_effectives(query, [project_id])
    amounts = list(rows.only("project_id", "values"))
    summary = totals(amounts)
    page = (
        rows.select_related("row")
        .only("row__name", "row__role", "values", "effective_at")
        .order_by("person_id", "pk")[offset : offset + limit]
    )
    return {
        "count": len(amounts),
        "total_days": summary["total_days"],
        "missing_count": summary["missing_count"],
        "items": [
            {
                "id": row.pk,
                "name": row.row.name,
                "role": row.row.role,
                "attendance_days": row.values.get("attendance_days"),
                "effective_at": row.effective_at,
            }
            for row in page
        ],
    }


def month_result(month, rows, status=""):
    return dict(
        id=month.pk,
        owner_pm_id=month.owner_pm_id,
        owner_pm_name=month.owner_pm.name,
        month=month.month.strftime("%Y-%m"),
        version=month.version,
        effective_count=len(rows) if rows is not None else None,
        latest_status=status,
        latest_change_id=getattr(month, "_latest_change_id", None),
        totals=totals(rows) if rows is not None else None,
    )


def submittable_months(actor, query):
    _, scopes, person = month_authorization(actor)
    if not person or scopes.get(SUBMIT) not in {"self", "all"}:
        raise PermissionDenied
    pa_projects = ProjectRoleAssignment.objects.filter(person_id=person, role="PA").values(
        "project_id"
    )
    implicit = Project.objects.filter(pm_id=OuterRef("owner_pm_id")).filter(
        Q(pm_id=person) | Q(pk__in=pa_projects)
    )
    responsibility = (
        AttendanceResponsibility.objects.filter(
            owner_pm_id=OuterRef("owner_pm_id"), active=True, from_month__lte=OuterRef("month")
        )
        .filter(Q(to_month__isnull=True) | Q(to_month__gte=OuterRef("month")))
        .filter(Q(owner_pm_id=person) | Q(pa_delegates=person) | Q(project_id__in=pa_projects))
        .filter(Q(project__isnull=False) | Q(department__status="ACTIVE"))
    )
    former_pm = Q(pk__in=_former_pm_month_ids(query, person, pa_projects))
    return query.alias(
        _implicit_submission=Exists(implicit), _explicit_submission=Exists(responsibility)
    ).filter(
        Q(_implicit_submission=True) | Q(_explicit_submission=True) | former_pm,
        current_employee_q(allow_leaving=True, prefix="owner_pm__"),
    )


def _former_pm_month_ids(query, person, pa_projects):
    """负责人在该月做过、现已改派的项目 PM 的月份：负责人本人，或该项目 PA 可提交。"""
    own = former_pm_candidates(person)
    # 没有任期记录的 PA 项目只有当前 PM，已由上面的当前 PM 条件覆盖。
    pa, pa_pms = recorded_pm_history(pa_projects.values_list("project_id", flat=True))
    owners = ({person} if own else set()) | pa_pms
    if not owners:
        return []
    months = list(query.filter(owner_pm_id__in=owners).values_list("pk", "owner_pm_id", "month"))
    if not months:
        return []
    tenure = PmTenure(own | pa, min(row[2] for row in months), max(row[2] for row in months))
    return [
        pk
        for pk, owner_id, month in months
        if any(
            tenure.held(project_id, owner_id, month)
            for project_id in (own if owner_id == person else set()) | pa
        )
    ]


def month_list(actor, params):
    offset, limit = pagination(params)
    selected = month_value(params["month"]) if params.get("month") else None
    _, scopes, person = month_authorization(actor)
    can_read = scopes.get(VIEW, "none") != "none"
    latest = AttendanceMonthChange.objects.filter(month_id=OuterRef("pk")).order_by(
        "-submitted_at", "-pk"
    )
    query = AttendanceMonth.objects.select_related("owner_pm").annotate(
        _latest_change_id=Subquery(latest.values("pk")[:1]),
        _latest_status=Subquery(latest.values("status")[:1]),
    )
    if selected:
        query = query.filter(month=selected)
    global_read = scopes.get(VIEW_SUMMARY) == "all" and scopes.get(VIEW) == "all"
    visible = visible_effectives(actor, selected) if can_read else None
    if not can_read:
        query = submittable_months(actor, query)
    elif not global_read:
        own = Q(owner_pm_id=person) if scopes.get(VIEW) in {"self", "all"} else Q(pk__in=[])
        accessible = Q(pk__in=visible.values("month_id")) | own
        if person and scopes.get(SUBMIT) in {"self", "all"}:
            submittable_base = AttendanceMonth.objects.all()
            if selected:
                submittable_base = submittable_base.filter(month=selected)
            if params.get("owner_pm_id"):
                submittable_base = submittable_base.filter(owner_pm_id=params["owner_pm_id"])
            metadata = submittable_months(actor, submittable_base).values("pk")
            accessible |= Q(pk__in=metadata)
        query = query.filter(accessible)
    if params.get("owner_pm_id"):
        query = query.filter(owner_pm_id=params["owner_pm_id"])
    total = query.count()
    page = list(query.order_by("-month", "owner_pm_id")[offset : offset + limit])
    grouped = {m.pk: [] for m in page}
    if visible is not None:
        for row in visible.filter(month_id__in=grouped):
            grouped[row.month_id].append(row)
    items = []
    for m in page:
        own_read = scopes.get(VIEW) in {"self", "all"} and person == m.owner_pm_id
        full_view = global_read or own_read
        if not full_view:
            m._latest_change_id = None
        items.append(
            month_result(
                m,
                grouped[m.pk] if scopes.get(VIEW) in {"self", "all"} else None,
                (m._latest_status or "") if full_view else "",
            )
        )
    return dict(items=items, total=total)


def month_detail(actor, month_id):
    month = get_object_or_404(AttendanceMonth.objects.select_related("owner_pm"), pk=month_id)
    try:
        require_month_access(actor, month)
    except PermissionDenied:
        require_month_access(actor, month, submit=True)
        return month_result(month, None)
    rows = list(visible_effectives(actor, month.month).filter(month=month))
    status = ""
    _, scopes, person = month_authorization(actor)
    if person == month.owner_pm_id or (
        scopes.get(VIEW_SUMMARY) == "all" and scopes.get(VIEW) == "all"
    ):
        latest = month.changes.order_by("-submitted_at", "-pk").first()
        status = latest.status if latest else ""
        month._latest_change_id = latest.pk if latest else None
    return month_result(month, rows, status)


def month_effective_targets(actor, month_id):
    month = get_object_or_404(AttendanceMonth, pk=month_id)
    require_month_access(actor, month)
    # Choices use the exact read projection, not submission authority or the current page.
    rows = visible_effectives(actor, month.month).filter(month=month)
    targets = {}
    for row in rows.values(
        "project_id",
        "project__project_code",
        "project__project_name",
        "department_id",
        "department__organization_code",
        "department__organization_name",
    ).distinct():
        kind = "PROJECT" if row["project_id"] else "DEPARTMENT"
        key = "project" if kind == "PROJECT" else "department"
        pk = row[key + "_id"]
        targets[(kind, pk)] = dict(
            target_type=kind,
            target_id=pk,
            code=row["project__project_code"]
            if kind == "PROJECT"
            else row["department__organization_code"],
            name=row["project__project_name"]
            if kind == "PROJECT"
            else row["department__organization_name"],
        )
    return dict(
        items=sorted(
            targets.values(),
            key=lambda item: (item["target_type"], item["name"], item["target_id"]),
        ),
        total=len(targets),
    )


def month_effective(actor, month_id, params):
    month = get_object_or_404(AttendanceMonth, pk=month_id)
    require_month_access(actor, month)
    offset, limit = pagination(params)
    query = (
        visible_effectives(actor, month.month)
        .filter(month=month)
        .select_related("person", "project", "department")
    )
    search = params.get("search", "").strip()
    if search:
        query = query.filter(
            Q(person__name__icontains=search)
            | Q(person__employee_no__icontains=search)
            | Q(project__project_name__icontains=search)
            | Q(project__project_code__icontains=search)
            | Q(department__organization_name__icontains=search)
        )
    if params.get("target_type") == "PROJECT":
        query = query.filter(project__isnull=False)
    elif params.get("target_type") == "DEPARTMENT":
        query = query.filter(department__isnull=False)
    target_id = params.get("target_id")
    if target_id is not None:
        from ninja.errors import HttpError

        if (
            type(target_id) is not int
            or target_id <= 0
            or params.get("target_type") not in {"PROJECT", "DEPARTMENT"}
        ):
            raise HttpError(422, "请选择有效的归集类型和对象")
        field = "project_id" if params["target_type"] == "PROJECT" else "department_id"
        query = query.filter(**{field: target_id})
    try:
        editable = authorized_targets(actor, month.owner_pm_id, month.month, submit=True)[2]
    except PermissionDenied:
        editable = {}
    items = []
    for row in query.order_by("pk")[offset : offset + limit]:
        key = ("PROJECT", row.project_id) if row.project_id else ("DEPARTMENT", row.department_id)
        items.append(
            dict(
                id=row.pk,
                version=row.version,
                person_id=row.person_id,
                employee_no=row.person.employee_no or "",
                name=row.person.name,
                target_type=key[0],
                target_id=key[1],
                target_name=row.project.project_name
                if row.project_id
                else row.department.organization_name,
                values=row.values,
                row_id=row.row_id,
                submitted_at=row.submitted_at,
                effective_at=row.effective_at,
                can_edit=key in editable,
            )
        )
    return dict(items=items, total=query.count())


def month_summary(actor, params):
    month = month_value(params["month"])
    offset, limit = pagination(params)
    global_scope = not params.get("owner_pm_id")
    if global_scope:
        require_global_read(actor)
    query = visible_effectives(actor, month)
    if not global_scope:
        authorized_targets(actor, params["owner_pm_id"], month)
        query = query.filter(month__owner_pm_id=params["owner_pm_id"])
    people = Person.objects.filter(pk__in=query.values("person_id")).order_by("pk")
    total = people.count()
    page = list(people[offset : offset + limit])
    rows = list(query.filter(person_id__in=[p.pk for p in page]).select_related("month__owner_pm"))
    grouped = {p.pk: [] for p in page}
    for row in rows:
        grouped[row.person_id].append(row)
    items = []
    for person in page:
        person_rows = grouped[person.pk]
        owners = {}
        for row in person_rows:
            owners.setdefault(row.month.owner_pm_id, []).append(row)
        owner_totals = [
            dict(
                owner_pm_id=pk,
                owner_pm_name=owner_rows[0].month.owner_pm.name,
                **totals(owner_rows),
            )
            for pk, owner_rows in sorted(owners.items())
        ]
        duplicate_count = 0
        if global_scope:
            projects = {}
            for row in person_rows:
                if row.project_id:
                    projects.setdefault(row.project_id, set()).add(row.month_id)
            duplicate_count = sum(len(owners) > 1 for owners in projects.values())
        items.append(
            dict(
                person_id=person.pk,
                name=person.name,
                employee_no=person.employee_no or "",
                **totals(person_rows),
                duplicate_count=duplicate_count,
                owners=owner_totals,
            )
        )
    return dict(items=items, total=total, scope="GLOBAL" if global_scope else "OWNER")


def duplicate_fingerprint(rows):
    return hashlib.sha256(
        json.dumps(sorted((r.pk, r.version) for r in rows), separators=(",", ":")).encode()
    ).hexdigest()


def require_global_read(actor):
    require_operation(actor, VIEW_SUMMARY)
    if month_authorization(actor)[1].get(VIEW) != "all":
        raise PermissionDenied


def month_duplicates(actor, params):
    require_global_read(actor)
    month = month_value(params["month"])
    offset, limit = pagination(params)
    query = visible_effectives(actor, month).filter(project__isnull=False)
    groups = (
        query.values("person_id", "project_id")
        .annotate(owner_count=Count("month__owner_pm_id", distinct=True))
        .filter(owner_count__gt=1)
        .order_by("person_id", "project_id")
    )
    total = groups.count()
    page = list(groups[offset : offset + limit])
    keys = Q(pk__in=[])
    for group in page:
        keys |= Q(person_id=group["person_id"], project_id=group["project_id"])
    grouped = {}
    for row in query.filter(keys).select_related("person", "project").order_by("pk"):
        grouped.setdefault((row.person_id, row.project_id), []).append(row)
    reviews = {
        r.fingerprint: r
        for r in AttendanceDuplicateReview.objects.filter(
            month=month, fingerprint__in=[duplicate_fingerprint(rows) for rows in grouped.values()]
        )
    }
    items = []
    for (person_id, project_id), rows in grouped.items():
        fingerprint = duplicate_fingerprint(rows)
        review = reviews.get(fingerprint)
        items.append(
            dict(
                month=month.strftime("%Y-%m"),
                person_id=person_id,
                name=rows[0].person.name,
                employee_no=rows[0].person.employee_no or "",
                project_id=project_id,
                project_name=rows[0].project.project_name,
                fingerprint=fingerprint,
                effective_ids=[r.pk for r in rows],
                versions=[r.version for r in rows],
                outcome=review.outcome if review else "",
                note=review.note if review else "",
            )
        )
    return dict(items=items, total=total)
