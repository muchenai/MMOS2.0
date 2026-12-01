"""Session-scoped projections shared by the personnel roster and public pools."""

import re
from collections import defaultdict
from datetime import date

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.db.models import Exists, OuterRef, Q
from ninja.errors import HttpError

from modules.audit.services import business_operations_for_object
from modules.hr.models import Person
from modules.iam.services import (
    active_person_id,
    authorization_read_scope,
    business_has_permission,
    business_permission_scope,
)

from ..models import (
    AcceptanceBatch,
    PersonnelArrangement,
    PersonnelManagementPeriod,
    PersonnelOutputCase,
    PersonnelOutputObservation,
    Project,
    ProjectMember,
)
from ..models.personnel_scheduling import EXECUTED_SECONDMENT_STATUSES
from ..project_roles import is_project_operator, operator_filter
from .intern_rests import available_intern_rests
from .personnel_loans import (
    _historical_origin,
    authorize_historical_cancel,
)
from .personnel_reconciliation import _case_result, personnel_output_case, personnel_output_reviews
from .personnel_releases import available_personnel_releases
from .personnel_scheduling import SchedulingConflict, SchedulingVerificationRequired
from .personnel_scheduling_access import ACTIONS, active_schedule_actor
from .personnel_scheduling_state import (
    BUSINESS_ZONE,
    REST_EVIDENCE_SOURCE,
    WORK_PROJECT_STATUSES,
    covering_day,
    covering_secondments,
    day_start,
    is_overdue_loan,
    schedule_today,
    scheduling_classification,
)
from .personnel_todos import personnel_schedule_todos
from .scheduling_history import actor_name, history_rows


def _projects(actor):
    actor = active_schedule_actor(actor)
    person_id = active_person_id(actor)
    scope = business_permission_scope(actor, "annotation.read_personnel_schedule")
    if scope == "none":
        raise PermissionDenied
    projects = Project.objects.select_related("pm").prefetch_related("role_assignments")
    projects = projects.annotate(
        has_final=Exists(
            AcceptanceBatch.objects.filter(
                project_id=OuterRef("pk"), is_final=True, status="ACCEPTED"
            )
        )
    )
    operator = operator_filter(person_id)
    if scope == "self":
        projects = projects.filter(operator)
    elif scope == "all_except_self":
        projects = projects.exclude(operator)
    grants = [
        a
        for a in ACTIONS
        if a != "read"
        and person_id
        and business_has_permission(
            actor, f"annotation.{a}_personnel_schedule", owner_person_id=person_id
        )
    ]
    return {
        p.pk: dict(
            id=p.pk,
            name=p.project_name,
            project_code=p.project_code,
            pm_id=p.pm_id,
            pm_name=p.pm.name if p.pm else "",
            eligible_target=p.status in WORK_PROJECT_STATUSES and not p.has_final,
            actions=grants if p.pm_id and is_project_operator(p, person_id) else [],
        )
        for p in projects.order_by("project_name", "pk")
    }


def _plans():
    return PersonnelArrangement.objects.select_related("person", "manager", "project")


def _base(person, project, manager, kind, status, key, **extra):
    return dict(
        key=key,
        person_id=person.pk if person else None,
        name=person.name if person else "身份待核实",
        employee_no=(person.employee_no or "") if person else "",
        project_id=project.pk,
        project_name=project.project_name,
        manager_id=manager.pk if manager else None,
        manager_name=manager.name if manager else "",
        kind=kind,
        status=status,
        actions=[],
        **extra,
    )


def _plan_row(plan):
    return _base(
        plan.person,
        plan.project,
        plan.manager,
        plan.kind,
        plan.status,
        f"a:{plan.pk}",
        arrangement_id=plan.pk,
        version=plan.version,
        starts_on=plan.starts_on,
        ends_on=plan.ends_on,
        historical="historical_evidence" in plan.source,
        overdue=is_overdue_loan(plan),
    )


def _corrected_rest_receiver(leave, period):
    # The attendance record verifies the date. The correction's management proof records ownership.
    if not period or period.person_id != leave.person_id or period.starts_on != leave.restored_on:
        return None, None
    proof = period.evidence
    if (
        proof.source_system == REST_EVIDENCE_SOURCE
        and proof.source_key == f"output:{leave.pk}"
        and proof.snapshot.get("attendance_evidence_id") == leave.restoration_evidence_id
        and proof.snapshot.get("manager_id") == period.manager_id
    ):
        return proof.snapshot.get("project_id"), period.manager.name
    return None, None


def _rest_summary(plan, leave, claim, correction, period, projects):
    actual = planned = receiver_id = receiver_pm = None
    evidence = leave.restoration_evidence
    selected = plan.kind == "LEAVE" or (claim and plan.pk == claim.pk)
    affected_by_correction = (
        plan.status in {"ACTIVE", "SUPERSEDED"}
        and correction.get("baseline", {}).get("claim_id") == plan.pk
    )
    if (
        (selected or affected_by_correction)
        and leave.status == "RESTORED"
        and leave.restored_on
        and leave.restored_on >= leave.starts_on
        and evidence
        and evidence.verified
    ):
        actual = leave.restored_on
        if (
            selected
            and claim
            and claim.status == "ACTIVE"
            and claim.restored_on == actual
            and claim.restoration_evidence_id == evidence.pk
        ):
            receiver_id, receiver_pm = claim.project_id, claim.manager.name
        elif plan.kind == "LEAVE":
            receiver_id, receiver_pm = _corrected_rest_receiver(leave, period)
    elif (
        selected
        and claim
        and claim.status == "CONFIRMED"
        and leave.status == "CLAIMED"
        and not leave.restored_on
        and claim.starts_on >= leave.starts_on
    ):
        planned = claim.starts_on
        receiver_id, receiver_pm = claim.project_id, claim.manager.name
    receiver = projects.get(receiver_id)
    end = actual or planned
    return dict(
        starts_on=leave.starts_on,
        restored_on=actual,
        planned_resume_on=planned,
        rest_days=(end - leave.starts_on).days if end else None,
        original_pm_name=leave.manager.name or None,
        receiver_project_name=receiver["name"] if receiver else None,
        receiver_pm_name=receiver_pm if receiver else None,
    )


def _add_rest_summaries(rows, projects):
    # Enrich only the visible page and use the same project scope for both receiver fields.
    plans = (
        PersonnelArrangement.objects.filter(pk__in=[r["arrangement_id"] for r in rows])
        .select_related(
            "manager",
            "restoration_evidence",
            "leave_record__manager",
            "leave_record__restoration_evidence",
        )
        .in_bulk()
    )
    leaves = {
        plan.pk: plan if plan.kind == "LEAVE" else plan.leave_record for plan in plans.values()
    }
    claims = {
        claim.leave_record_id: claim
        for claim in PersonnelArrangement.objects.filter(
            leave_record_id__in={leave.pk for leave in leaves.values() if leave},
            kind="EXTRACT",
            status__in=["CONFIRMED", "ACTIVE"],
            occupies_leave=True,
        ).select_related("manager")
    }
    corrections = {
        leave.pk: leave.source.get("output_correction", {}) for leave in leaves.values() if leave
    }
    period_ids = {c.get("period_id") for c in corrections.values()} - {None}
    periods = (
        PersonnelManagementPeriod.objects.filter(
            superseded_at__isnull=True, evidence__verified=True
        )
        .select_related("evidence", "manager")
        .in_bulk(period_ids)
    )
    for row in rows:
        plan = plans.get(row["arrangement_id"])
        leave = leaves.get(row["arrangement_id"])
        if not plan or not leave or leave.kind != "LEAVE" or leave.person_id != plan.person_id:
            continue
        claim = claims.get(leave.pk)
        if claim and claim.person_id != leave.person_id:
            claim = None
        correction = corrections[leave.pk]
        row["rest_summary"] = _rest_summary(
            plan, leave, claim, correction, periods.get(correction.get("period_id")), projects
        )


def _public(actor, view, project_id, projects):
    if not projects:
        return []
    read_project = project_id or next(iter(projects))
    service = available_personnel_releases if view == "fulltime" else available_intern_rests
    ids = [r["arrangement_id"] for r in service(actor, project_id=read_project)]
    rows = []
    targets = [
        p
        for p in projects.values()
        if p["eligible_target"] and (not project_id or p["id"] == project_id)
    ]
    for plan in _plans().filter(pk__in=ids).order_by("starts_on", "pk"):
        row = _plan_row(plan)
        origin = projects.get(plan.project_id, {})
        if view == "intern":
            if any("extract" in p["actions"] for p in targets):
                row["actions"] = ["claim"]
        elif origin.get("pm_id") == plan.manager_id and origin.get("actions"):
            if "release" in origin["actions"]:
                row["actions"] = ["withdraw"]
        elif any("request" in p["actions"] and p["id"] != plan.project_id for p in targets):
            row["actions"] = ["transfer", "loan"]
        row["classification"] = "FULL_TIME" if view == "fulltime" else "INTERN"
        if plan.person_id:
            row["_work_experience_summary"] = plan.person.work_experience_summary
        rows.append(row)
    if view == "intern":
        # A project party may still track its reserved leave. The target never
        # becomes a public filter and a reserved row cannot be claimed again.
        claims = (
            _plans()
            .select_related(
                "leave_record__person", "leave_record__manager", "leave_record__project"
            )
            .filter(
                Q(project_id__in=projects) | Q(leave_record__project_id__in=projects),
                kind="EXTRACT",
                status="CONFIRMED",
                occupies_leave=True,
                leave_record__status="CLAIMED",
            )
        )
        for claim in claims.order_by("pk"):
            row = _plan_row(claim.leave_record)
            row.update(classification="INTERN", ends_on=claim.starts_on)
            rows.append(row)
    return rows


def _roster(projects, project_ids):
    today = schedule_today()
    members = defaultdict(set)
    loans = defaultdict(dict)
    for pid, person_id in ProjectMember.objects.filter(
        project_id__in=project_ids,
        member_type="INTERNAL",
        person_id__isnull=False,
        status="ACTIVE",
        exited_at__isnull=True,
        joined_at__lt=day_start(today + today.resolution),
    ).values_list("project_id", "person_id"):
        members[pid].add(person_id)
    works = PersonnelArrangement.objects.filter(
        project_id__in=project_ids, kind="WORK", status__in=["ACTIVE", "ENDED"]
    )
    for pid, person_id in covering_day(works, today).values_list("project_id", "person_id"):
        members[pid].add(person_id)
    secondments = PersonnelArrangement.objects.filter(
        project_id__in=project_ids,
        kind="SECONDMENT",
        status__in=EXECUTED_SECONDMENT_STATUSES,
        ends_on__isnull=False,
    )
    # 超过计划截止日但尚未归还的借调仍在借入项目名单中，直到借入方归还。
    for loan in covering_secondments(secondments, today).order_by("pk"):
        members[loan.project_id].add(loan.person_id)
        loans[loan.project_id][loan.person_id] = loan
    ids = set().union(*members.values())
    # 人员类型取人员主库员工类型的当前值；只有一条已核实且覆盖今天的管理期间
    # 才能确定管理 PM，其他状态保留原因，供名单说明为什么不能办理。
    periods, unresolved = {}, {}
    for period in covering_day(
        PersonnelManagementPeriod.objects.select_related("manager", "evidence").filter(
            person_id__in=ids, superseded_at__isnull=True
        ),
        today,
    ):
        if period.person_id in periods or period.person_id in unresolved:
            periods.pop(period.person_id, None)
            unresolved[period.person_id] = "MANAGEMENT_PERIOD_CONFLICT"
        elif period.evidence.verified:
            periods[period.person_id] = period
        else:
            unresolved[period.person_id] = "MANAGEMENT_PERIOD_UNVERIFIED"
    releases = {
        p.person_id: p
        for p in _plans().filter(person_id__in=ids, kind="RELEASE", status="PUBLISHED")
    }
    models = Project.objects.in_bulk(project_ids)
    people = defaultdict(list)
    projects_by_person = defaultdict(list)
    for pid, person_ids in members.items():
        for person_id in person_ids:
            projects_by_person[person_id].append(pid)
    for person in Person.objects.filter(pk__in=ids).order_by("employee_no", "pk"):
        for pid in projects_by_person[person.pk]:
            people[pid].append(person)
    rows = []
    for pid in project_ids:
        project = projects[pid]
        for person in people[pid]:
            period, release = periods.get(person.pk), releases.get(person.pk)
            classification = scheduling_classification(person)
            if classification == "UNKNOWN":
                reason = "EMPLOYMENT_TYPE_UNMAPPED"
            elif period is None:
                reason = unresolved.get(person.pk, "NO_MANAGEMENT_PERIOD")
            else:
                reason = ""
            # Release plans only apply to full-time staff, so interns carry no
            # plan status unless a published plan really exists.
            if release:
                status = "PUBLISHED"
            elif classification == "INTERN":
                status = ""
            else:
                status = "UNPUBLISHED"
            loan = loans[pid].get(person.pk)
            row = _base(
                person,
                models[pid],
                period.manager if period else None,
                "PERSON",
                status,
                f"p:{pid}:{person.pk}",
                relation="BORROWED" if loan else "OWN",
                classification=classification,
                classification_reason=reason,
            )
            if loan:
                # 借入行带上借调本身，借入项目的 PM 或 PA 可直接归还。
                row.update(
                    arrangement_id=loan.pk,
                    version=loan.version,
                    starts_on=loan.starts_on,
                    ends_on=loan.ends_on,
                    overdue=is_overdue_loan(loan, today),
                )
                if loan.status == "ACTIVE" and "return" in project["actions"]:
                    row["actions"] = ["return"]
            elif period and period.manager_id == project["pm_id"]:
                rights = project["actions"]
                employed = person.status == "ACTIVE" and person.employment_status == "EMPLOYED"
                if release and release.project_id == pid:
                    row.update(
                        arrangement_id=release.pk,
                        version=release.version,
                        starts_on=release.starts_on,
                    )
                    if "release" in rights:
                        row["actions"] = ["withdraw", "release_date"]
                elif not release and employed and classification == "FULL_TIME":
                    row["actions"] = (["publish"] if "release" in rights else []) + (
                        ["transfer"] if "request" in rights else []
                    )
                elif employed and classification == "INTERN" and "leave" in rights:
                    row["actions"] = ["rest"]
            rows.append(row)
    return rows


def _can_cancel_history(actor, plan):
    try:
        authorize_historical_cancel(actor, plan, plan.manager_id)
    except (PermissionDenied, SchedulingVerificationRequired):
        return False
    return True


def _requests(actor, projects, todos, ids, *, rest=False, arrangement_id=None, project_filter=None):
    tasks = {t["arrangement_id"]: t for t in todos if t.get("arrangement_id")}
    visible = Q(project_id__in=ids) | Q(pk__in=tasks)
    if not rest:
        visible |= Q(source__original_project_id__in=list(ids)) & ~Q(status="PENDING")
    kinds = ["LEAVE", "EXTRACT"] if rest else ["TRANSFER", "SECONDMENT"]
    historical_requester = Q(
        manager_id=active_person_id(actor), source__has_key="historical_evidence", status="PENDING"
    )
    if project_filter:
        historical_requester &= Q(project_id=project_filter)
    if not rest:
        visible |= historical_requester
    plans = _plans().filter(visible, kind__in=[*kinds, "RELEASE"] if arrangement_id else kinds)
    if arrangement_id:
        plans = plans.filter(pk=arrangement_id)
    rows = []
    original_pms = []
    for plan in plans.order_by("-pk"):
        row = _plan_row(plan)
        historical_cancel = (
            row["historical"]
            and plan.status in {"PENDING", "CONFIRMED"}
            and _can_cancel_history(actor, plan)
        )
        if (
            plan.project_id not in ids
            and plan.pk not in tasks
            and (plan.status == "PENDING" or plan.source.get("original_project_id") not in ids)
            and not historical_cancel
        ):
            continue
        rights = projects.get(plan.project_id, {}).get("actions", [])
        if plan.kind == "RELEASE" and plan.status == "PUBLISHED" and "release" in rights:
            row["actions"] = ["withdraw", "release_date"]
        suffix = "transfer" if plan.kind == "TRANSFER" else "loan"
        if plan.kind in {"TRANSFER", "SECONDMENT"}:
            original_pm_id = plan.source.get("original_pm_id")
            if type(original_pm_id) is int:
                original_pms.append((row, original_pm_id))
            if plan.status in {"PENDING", "CONFIRMED"} and (
                historical_cancel if row["historical"] else "change" in rights
            ):
                row["actions"].append("cancel_" + suffix)
                if plan.status == "CONFIRMED" and suffix == "transfer" and not row["historical"]:
                    row["actions"].append("edit_transfer")
            if plan.status == "ACTIVE" and suffix == "loan" and "return" in rights:
                row["actions"].append("return")
            t = tasks.get(plan.pk)
            if t and t["kind"] == "PERSONNEL_CONFIRM":
                row.update(action_project_id=t["project_id"], action_pm_id=t["represented_pm_id"])
                row["actions"].append(
                    "decide_" + ("backfill_" if row["historical"] else "") + suffix
                )
        elif plan.status == "CONFIRMED":
            if plan.kind == "LEAVE" and "change" in rights:
                row["actions"].append("cancel_rest")
            elif plan.kind == "EXTRACT" and "change" in rights:
                row["actions"].append("cancel_claim")
        rows.append(row)
    names = dict(
        Person.objects.filter(pk__in={pm_id for _, pm_id in original_pms}).values_list("pk", "name")
    )
    for row, pm_id in original_pms:
        row["original_pm_name"] = names.get(pm_id)
    return rows


def _case_row(result, tasks):
    people = Person.objects.in_bulk([v for v in [result["person_id"], result["using_pm_id"]] if v])
    row = _base(
        people.get(result["person_id"]),
        Project.objects.get(pk=result["project_id"]),
        people.get(result["using_pm_id"]),
        "CASE",
        result["status"],
        f"c:{result['case_id']}",
        case_id=result["case_id"],
        starts_on=result["starts_on"],
        ends_on=result["ends_on"],
        reason=result["reason"],
        details=result["details"],
    )
    uncovered = {
        date.fromisoformat(d["work_date"])
        for d in result["details"]
        if not d["resolved"] and not d["pending"]
    }
    if result["reason"] == "UNCOVERED" and uncovered and result["case_id"] in tasks:
        row["actions"] = ["backfill"]
        choices = []
        works = PersonnelArrangement.objects.filter(
            person_id=result["person_id"],
            manager_id=result["manager_id"],
            kind="WORK",
            status__in=["ACTIVE", "ENDED"],
        ).exclude(project_id=result["project_id"])
        for pid, name in works.values_list("project_id", "project__project_name").distinct():
            for day in uncovered:
                try:
                    _historical_origin(result["person_id"], pid, (day, day))
                except (SchedulingVerificationRequired, SchedulingConflict):
                    continue
                choices.append(dict(id=pid, name=name))
                break
        row["origin_choices"] = choices
    return row


def _reviews(actor, project_ids, tasks):
    by_project = defaultdict(list)
    for case in PersonnelOutputCase.objects.filter(
        project_id__in=project_ids, closed_at__isnull=True
    ).order_by("starts_on", "pk"):
        result = _case_result(case)
        if result["status"] != "CLOSED":
            by_project[case.project_id].append(result)
    reviews = [row for pid in project_ids for row in by_project[pid]]
    for task in tasks:
        if task.get("case_id") and task["project_id"] not in project_ids:
            reviews.append(
                personnel_output_case(actor, project_id=task["project_id"], case_id=task["case_id"])
            )
    return reviews


@authorization_read_scope
def scheduling_workspace(actor):
    projects = _projects(actor)
    tasks = personnel_schedule_todos(actor)
    assigned = [t["arrangement_id"] for t in tasks if t.get("arrangement_id")]
    pending = PersonnelArrangement.objects.filter(
        Q(project_id__in=projects) | Q(pk__in=assigned),
        kind__in=["TRANSFER", "SECONDMENT"],
        status="PENDING",
    )
    return dict(
        projects=list(projects.values()),
        can_handle_assigned=any(
            t["kind"] in {"PERSONNEL_CONFIRM", "PERSONNEL_BACKFILL"} for t in tasks
        ),
        fulltime=len(_public(actor, "fulltime", None, projects)),
        interns=sum(r["status"] == "ACTIVE" for r in _public(actor, "intern", None, projects)),
        confirm=pending.count(),
        reviews=len(_reviews(actor, projects, tasks)),
    )


def _output_check(plan_id, projects):
    plan = PersonnelArrangement.objects.select_related("leave_record").get(pk=plan_id)
    expected = plan.project_id
    if plan.kind == "TRANSFER" and plan.status in {"ACTIVE", "ENDED"}:
        day = plan.starts_on
    elif plan.kind == "EXTRACT" and plan.status in {"ACTIVE", "SUPERSEDED"} and plan.leave_record:
        day = plan.leave_record.restored_on
    elif plan.kind == "LEAVE" and plan.status == "RESTORED":
        day = plan.restored_on
        expected = (
            PersonnelArrangement.objects.filter(
                leave_record=plan, kind="EXTRACT", status__in=["ACTIVE", "SUPERSEDED"]
            )
            .order_by("-pk")
            .values_list("project_id", flat=True)
            .first()
        )
    else:
        return None
    if not day:
        return None
    actual = set(
        PersonnelOutputObservation.objects.filter(
            person_id=plan.person_id,
            work_date=day,
            current=True,
            reason="",
            evidence__verified=True,
            project_id__in=projects,
        ).values_list("project_id", flat=True)
    )
    if not actual:
        status = "NEEDS_VERIFICATION"
    elif expected not in projects:
        status = "ACTUAL_ATTENDANCE"
    elif actual == {expected}:
        status = "TARGET_ATTENDANCE"
    else:
        status = "PROJECT_DIFFERENCE"
    return {
        "work_date": day,
        "status": status,
        "projects": [{"id": pk, "name": projects[pk]["name"]} for pk in sorted(actual)],
    }


def _audit_timeline(actor, row):
    fields = {
        "version",
        "starts_on",
        "ends_on",
        "restored_on",
        "planned_restoration",
        "planned_ends_on",
        "decided_at",
        "confirmed_at",
        "status",
        "evidence_id",
        "project_id",
        "represented_pm_id",
        "decision_reason",
        "management_period_version",
        "restoration_evidence_id",
    }

    def snapshot(values):
        return {k: str(v) for k, v in values.items() if k in fields and v is not None}

    return [
        dict(
            action=event.action.removeprefix("personnel_schedule."),
            actor_name=actor_name(event.actor),
            recorded_at=event.created_at.astimezone(BUSINESS_ZONE).isoformat(),
            before=snapshot(event.before),
            after=snapshot(event.after),
        )
        for event in business_operations_for_object(
            actor=actor, object_type="personnel_schedule", object_id=row["arrangement_id"]
        )
        .filter(after__arrangement_id=row["arrangement_id"], after__person_id=row["person_id"])
        .select_related("actor__userpersonlink__person")
    ]


# 申请记录与待办中心共用同一份待办投影，按待办筛选的条数与待办计数一致。
_REQUEST_TODOS = {"PERSONNEL_CONFIRM": "confirm", "PERSONNEL_RETURN": "return"}


def _todo_first(rows, tasks, todo):
    """按待办类型筛选申请记录；不筛选时待我处理的记录排在最前，其余保持原顺序。"""
    pending = {
        t["arrangement_id"]: _REQUEST_TODOS[t["kind"]] for t in tasks if t["kind"] in _REQUEST_TODOS
    }
    if todo:
        rows = [r for r in rows if pending.get(r.get("arrangement_id")) == todo]
    return sorted(rows, key=lambda r: r.get("arrangement_id") not in pending)


@authorization_read_scope
def scheduling_rows(
    actor,
    *,
    view,
    project_id=None,
    arrangement_id=None,
    case_id=None,
    row_key="",
    search="",
    manager_id=None,
    classification="",
    relation="",
    status="",
    starts_from=None,
    starts_to=None,
    availability="",
    todo=None,
    offset=0,
    limit=20,
    select_all=False,
):
    if todo and view != "requests":
        raise HttpError(422, "待我处理筛选仅适用于申请记录")
    projects = _projects(actor)
    ids = [project_id] if project_id else list(projects)
    tasks = personnel_schedule_todos(actor) if view in {"requests", "cases", "rests"} else []
    if project_id:
        tasks = [t for t in tasks if t["project_id"] == project_id]
    if view == "history":
        result = history_rows(
            actor,
            projects,
            project_id=project_id,
            arrangement_id=arrangement_id,
            row_key=row_key,
            search=search,
            manager_id=manager_id,
            status=status,
            offset=offset,
            limit=limit,
            select_all=select_all,
        )
        if row_key or arrangement_id:
            for row in result["items"]:
                if row.get("arrangement_id") and row["project_id"] in projects:
                    row["timeline"] = _audit_timeline(actor, row)
        return result
    if (case_id or arrangement_id) and not project_id:
        raise HttpError(422, "缺少项目编号")
    if case_id and view == "cases":
        try:
            results = [personnel_output_case(actor, project_id=project_id, case_id=case_id)]
        except ObjectDoesNotExist:
            raise HttpError(404, "记录已失效") from None
    elif (
        project_id
        and project_id not in projects
        and not (
            view == "requests"
            and arrangement_id
            and any(
                _can_cancel_history(actor, plan)
                for plan in _plans().filter(
                    pk=arrangement_id,
                    project_id=project_id,
                    manager_id=active_person_id(actor),
                    source__has_key="historical_evidence",
                    kind__in=["TRANSFER", "SECONDMENT"],
                )
            )
        )
        and not any(
            t.get("arrangement_id") == arrangement_id
            and arrangement_id
            and t["project_id"] == project_id
            for t in tasks
        )
    ):
        raise PermissionDenied
    elif view == "cases":
        if project_id and project_id not in projects:
            results = personnel_output_reviews(actor, project_id=project_id)
        else:
            results = _reviews(actor, ids, tasks)
    if view == "cases":
        relevant = {t["case_id"] for t in tasks if t["kind"] == "PERSONNEL_BACKFILL"}
        rows = [_case_row(r, relevant) for r in results]
    elif view in {"requests", "rests"}:
        rows = _requests(
            actor,
            projects,
            tasks,
            ids,
            rest=view == "rests",
            arrangement_id=arrangement_id,
            project_filter=project_id,
        )
        if view == "requests":
            rows = _todo_first(rows, tasks, todo)
    elif view in {"fulltime", "intern"}:
        rows = _public(actor, view, project_id, projects)
    elif view == "roster":
        rows = _roster(projects, ids)
    else:
        raise HttpError(422, "未知人员列表")
    if arrangement_id or row_key:
        rows = [
            r
            for r in rows
            if (not arrangement_id or r.get("arrangement_id") == arrangement_id)
            and (not row_key or r["key"] == row_key)
        ]
        if not rows:
            raise HttpError(404, "安排已失效")
        for row in rows:
            if row.get("arrangement_id") and (
                row["project_id"] in projects or row.get("action_project_id")
            ):
                row["timeline"] = _audit_timeline(actor, row)
            if view in {"requests", "rests"} and row["kind"] in {"TRANSFER", "LEAVE", "EXTRACT"}:
                row["output_check"] = _output_check(row["arrangement_id"], projects)
    terms = [v.casefold() for v in re.split(r"[\s,，;；、]+", search) if v]
    pool_search = bool(terms and view in {"fulltime", "intern"})
    if view in {"fulltime", "intern"}:
        for row in rows:
            summary = row.pop("_work_experience_summary", None)
            if pool_search and summary:
                sentences = re.split(r"(?<=[。！？!?])|(?<=\.)\s+|\n+", summary)
                row["workExperienceMatch"] = next(
                    (s.strip() for s in sentences if any(t in s.casefold() for t in terms)), None
                )
    today = schedule_today().isoformat()

    def matches(row):
        start = str(row.get("starts_on") or "")
        return (
            (
                not terms
                or row.get("workExperienceMatch")
                or any(
                    t in row["name"].casefold() or t in (row["employee_no"] or "").casefold()
                    for t in terms
                )
            )
            and (not manager_id or row["manager_id"] == manager_id)
            and (not classification or row.get("classification") == classification)
            and (not relation or row.get("relation") == relation)
            and (not status or row["status"] == status)
            and (not starts_from or start and start >= str(starts_from))
            and (not starts_to or start and start <= str(starts_to))
            and (
                not availability
                or start
                and ((start <= today) if availability == "now" else (start > today))
            )
        )

    managers = sorted(
        {(r["manager_id"], r["manager_name"]) for r in rows if r["manager_id"]},
        key=lambda pair: pair[1],
    )
    rows = [r for r in rows if matches(r)]
    if pool_search:
        summary_matches = {}
        for row in rows:
            if row.get("workExperienceMatch"):
                summary_matches.setdefault(row["person_id"], row)
        rows = [
            row
            for row in rows
            if row["person_id"] not in summary_matches or summary_matches[row["person_id"]] is row
        ]
    if view == "roster" and not project_id:
        unique = {}
        for row in sorted(
            rows,
            key=lambda r: (
                not bool(r["actions"]),
                not bool(r.get("arrangement_id")),
                r["project_id"],
            ),
        ):
            unique.setdefault(row["person_id"], row)
        rows = sorted(unique.values(), key=lambda r: (r["employee_no"], r["person_id"]))
    if select_all:
        rows = [r for r in rows if r["actions"]]
    items = rows if select_all else rows[offset : offset + limit]
    if view in {"intern", "rests"}:
        _add_rest_summaries([r for r in items if r["kind"] in {"LEAVE", "EXTRACT"}], projects)
    return dict(
        total=len(rows),
        items=items,
        managers=[dict(id=pk, name=name) for pk, name in managers],
    )
