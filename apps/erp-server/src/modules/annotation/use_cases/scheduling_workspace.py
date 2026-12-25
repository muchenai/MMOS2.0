"""Session-scoped projections shared by the personnel roster and public pools."""

import re
from collections import defaultdict
from contextlib import suppress
from datetime import date
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.db.models import Case, Exists, F, OuterRef, Q, When
from ninja.errors import HttpError

from modules.audit.services import business_operations_for_object
from modules.hr import services as hr_services
from modules.hr.models import Person
from modules.iam.services import (
    active_person_id,
    authorization_read_scope,
    business_authorization_summary,
)

from ..models import (
    PersonnelArrangement,
    PersonnelManagementPeriod,
    PersonnelOutputCase,
    PersonnelOutputObservation,
    PersonnelScheduleExecution,
    Project,
    ProjectMember,
    ProjectOutputSyncJob,
)
from ..models.personnel_scheduling import EXECUTED_SECONDMENT_STATUSES
from ..project_roles import is_project_operator
from ..project_status import TERMINAL_PROJECT_STATUSES
from .intern_rests import available_intern_rests
from .personnel_digest import digest_reviews
from .personnel_loans import (
    _historical_origin,
    authorize_historical_cancel,
)
from .personnel_reconciliation import (
    CLOCKIN_WITHOUT_OUTPUT,
    _case_result,
    case_group_key,
    complete_case_histories,
    personnel_output_case,
    personnel_output_reviews,
    preload_clockin_rows,
    review_cases,
)
from .personnel_releases import available_personnel_releases, published_releases
from .personnel_scheduling import SchedulingConflict, SchedulingVerificationRequired
from .personnel_scheduling_access import ACTIONS, active_schedule_actor, readable_schedule_projects
from .personnel_scheduling_state import (
    BUSINESS_ZONE,
    REST_EVIDENCE_SOURCE,
    WORK_PROJECT_STATUSES,
    covering_day,
    covering_secondments,
    day_start,
    effective_rest_mode,
    is_overdue_loan,
    loan_return_fields,
    schedule_today,
    scheduling_classification,
    source_dict,
    unreturned_secondments,
)
from .personnel_todos import _return_todos, personnel_schedule_todos
from .scheduling_history import actor_name, history_rows


def _projects(actor, *, project_id=None):
    actor = active_schedule_actor(actor)
    person_id = active_person_id(actor)
    scopes = business_authorization_summary(actor)["scopes"]
    scope = scopes.get("annotation.read_personnel_schedule", "none")
    projects = (
        readable_schedule_projects(scope, person_id)
        .select_related("pm")
        .only("pk", "project_code", "project_name", "status", "pm__name")
        .prefetch_related("role_assignments")
    )
    if project_id:
        projects = projects.filter(pk=project_id)
    grants = [
        a
        for a in ACTIONS
        if a != "read"
        and person_id
        and scopes.get(f"annotation.{a}_personnel_schedule") in {"all", "self"}
    ]
    return {
        p.pk: dict(
            id=p.pk,
            name=p.project_name,
            project_code=p.project_code,
            pm_id=p.pm_id,
            pm_name=p.pm.name if p.pm else "",
            # 需求 10.1 左侧只列未结束项目：终态或最终验收已通过都算已结束。
            # 已结束项目仍返回，供“全部项目”里遗留人员的办理、上下文和历史查询使用。
            current=p.status not in TERMINAL_PROJECT_STATUSES and not p.has_final,
            eligible_target=p.status in WORK_PROJECT_STATUSES and not p.has_final,
            actions=grants if p.pm_id and is_project_operator(p, person_id) else [],
        )
        for p in projects.order_by("project_name", "pk")
    }


def _plans():
    return PersonnelArrangement.objects.select_related(
        "person", "person__manager", "manager", "project"
    )


def _apply_live_manager(row, person):
    """统一「当前所属 PM」取数口径：实时读取人员主库直属经理（hr.Person.manager）。"""
    live_manager = person.manager if person and person.manager_id else None
    row["manager_id"] = live_manager.pk if live_manager else None
    row["manager_name"] = live_manager.name if live_manager else ""
    return row


def _base(person, project_id, project_name, manager, kind, status, key, project_code=None, **extra):
    return dict(
        key=key,
        person_id=person.pk if person else None,
        name=person.name if person else "身份待核实",
        employee_no=(person.employee_no or "") if person else "",
        project_id=project_id,
        project_name=project_name,
        project_code=project_code or None,
        manager_id=manager.pk if manager else None,
        manager_name=manager.name if manager else "",
        kind=kind,
        status=status,
        actions=[],
        **extra,
    )


def _plan_row(plan):
    source = source_dict(plan.source)
    rest_mode = effective_rest_mode(plan)
    source_pm_name = None
    if plan.kind == "LEAVE":
        source_pm_name = (
            str(
                source.get("source_pm_name") or (plan.manager.name if plan.manager else "") or ""
            ).strip()
            or None
        )
    return _base(
        plan.person,
        plan.project_id,
        plan.project.project_name,
        plan.manager,
        plan.kind,
        plan.status,
        f"a:{plan.pk}",
        project_code=plan.project.project_code,
        arrangement_id=plan.pk,
        version=plan.version,
        starts_on=plan.starts_on,
        ends_on=plan.ends_on,
        rest_mode=rest_mode,
        resolution_kind=plan.resolution_kind or "",
        source_pm_name=source_pm_name,
        decided_at=str(source.get("decided_at") or source.get("confirmed_at") or ""),
        historical="historical_evidence" in source,
        **{"overdue": is_overdue_loan(plan), **loan_return_fields(plan)},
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
    ):
        if (
            selected
            and claim
            and claim.kind == "SECONDMENT"
            and claim.status in {"ACTIVE", "RETURNED", "ENDED"}
            and leave.resolution_kind == "BORROWED_END"
        ):
            actual = leave.restored_on
            receiver_id, receiver_pm = claim.project_id, claim.manager.name
        elif evidence and evidence.verified:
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
        and claim.status in {"PENDING", "CONFIRMED"}
        and not leave.restored_on
        and claim.starts_on >= leave.starts_on
        and (leave.status == "CLAIMED" or claim.kind == "SECONDMENT")
    ):
        planned = claim.starts_on
        receiver_id, receiver_pm = claim.project_id, claim.manager.name
    receiver = projects.get(receiver_id)
    end = actual or planned
    leave_mode = effective_rest_mode(leave)
    leave_src = source_dict(leave.source)
    return dict(
        starts_on=leave.starts_on,
        restored_on=actual,
        planned_resume_on=planned,
        rest_days=(end - leave.starts_on).days if end else None,
        original_pm_name=leave.manager.name or None,
        receiver_project_name=receiver["name"] if receiver else None,
        receiver_pm_name=receiver_pm if receiver else None,
        rest_mode=leave_mode,
        planned_ends_on=leave.ends_on if leave_mode == "PLANNED" else None,
        resolution_kind=leave.resolution_kind or "",
        source_pm_name=(
            str(leave_src.get("source_pm_name") or leave.manager.name or "").strip() or None
        ),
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
            kind__in=["EXTRACT", "SECONDMENT"],
            status__in=["PENDING", "CONFIRMED", "ACTIVE", "RETURNED", "ENDED"],
            occupies_leave=True,
        ).select_related("manager")
    }
    corrections = {
        leave.pk: (
            value
            if isinstance((value := source_dict(leave.source).get("output_correction")), dict)
            else {}
        )
        for leave in leaves.values()
        if leave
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
        if view == "fulltime" or (view == "intern" and effective_rest_mode(plan) == "PLANNED"):
            _apply_live_manager(row, plan.person)
        origin = projects.get(plan.project_id, {})
        if view == "intern":
            if effective_rest_mode(plan) == "PLANNED":
                origin_actions = origin.get("actions", ())
                if origin.get("pm_id") == plan.manager_id and (
                    "leave" in origin_actions or "change" in origin_actions
                ):
                    row["actions"] = (
                        ["edit_rest", "cancel_rest", "convert_rest_direct"]
                        if plan.status == "CONFIRMED"
                        else ["edit_rest", "recall_rest", "convert_rest_direct"]
                    )
                elif any(
                    ("request" in p["actions"] or "extract" in p["actions"])
                    and p["pm_id"] != plan.manager_id
                    for p in targets
                ):
                    row["actions"] = ["borrow_rest"]
            elif any("extract" in p["actions"] for p in targets):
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
    if view == "fulltime":
        # 已同意待生效的长期使用保留为不可提取只读行，明确去向与生效日；
        # 未归还短期使用遵循 2026-11-28 规则继续从全职池隐藏。
        listed_people = {r["person_id"] for r in rows if r["person_id"]}
        confirmed_transfers = (
            PersonnelArrangement.objects.filter(kind="TRANSFER", status="CONFIRMED")
            .exclude(person_id__in=listed_people)
            .exclude(person__employment_status="LEFT")
            .select_related("project")
        )
        # 申请后可能撤回并重新发布。生效前来源和可用日期取当前释放，去向取确认安排。
        releases = {
            release.person_id: release
            for release in published_releases()
            .filter(
                ~Exists(unreturned_secondments(OuterRef("person_id"))),
                person_id__in=confirmed_transfers.values("person_id"),
            )
            .exclude(person__employment_status="LEFT")
            .select_related("person", "person__manager", "manager", "project")
        }
        for transfer in confirmed_transfers.filter(person_id__in=releases).order_by(
            "starts_on", "pk"
        ):
            release = releases.pop(transfer.person_id, None)
            if release is None:
                continue
            row = _apply_live_manager(_plan_row(release), release.person)
            row.update(
                classification="FULL_TIME",
                _work_experience_summary=release.person.work_experience_summary,
                confirmed_plan_kind=transfer.kind,
                confirmed_plan_status=transfer.status,
                confirmed_plan_project_name=transfer.project.project_name,
                confirmed_plan_starts_on=transfer.starts_on,
                confirmed_plan_ends_on=transfer.ends_on,
            )
            rows.append(row)
    if view == "intern":
        # A project party may still track its reserved leave. The target never
        # becomes a public filter and a reserved row cannot be claimed again.
        claims = (
            _plans()
            .select_related(
                "leave_record__person",
                "leave_record__person__manager",
                "leave_record__manager",
                "leave_record__project",
            )
            .filter(
                Q(project_id__in=projects) | Q(leave_record__project_id__in=projects),
                kind__in=["EXTRACT", "SECONDMENT"],
                status__in=["PENDING", "CONFIRMED"],
                occupies_leave=True,
                leave_record__status__in=["CONFIRMED", "ACTIVE", "CLAIMED"],
                leave_record__restored_on__isnull=True,
            )
            .exclude(leave_record__person__employment_status="LEFT")
        )
        for claim in claims.order_by("pk"):
            row = _plan_row(claim.leave_record)
            if effective_rest_mode(claim.leave_record) == "PLANNED":
                _apply_live_manager(row, claim.leave_record.person)
            if claim.kind == "EXTRACT":
                row.update(classification="INTERN", ends_on=claim.starts_on)
            else:
                row.update(
                    classification="INTERN",
                    confirmed_plan_kind=claim.kind,
                    confirmed_plan_status=claim.status,
                    confirmed_plan_project_name=claim.project.project_name,
                    confirmed_plan_starts_on=claim.starts_on,
                    confirmed_plan_ends_on=claim.ends_on,
                )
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
    # 人员类型与所属 PM 均直接读取人员主库当前值（employment_type 与 manager）。
    releases = {
        p.person_id: p
        for p in PersonnelArrangement.objects.filter(
            person_id__in=ids, kind="RELEASE", status="PUBLISHED"
        ).only("person_id", "project_id", "version", "starts_on")
    }
    origin_project_ids = {
        source.get("original_project_id")
        for by_person in loans.values()
        for loan in by_person.values()
        for source in [source_dict(loan.source)]
        if type(source.get("original_project_id")) is int
    }
    origin_project_names = (
        dict(Project.objects.filter(pk__in=origin_project_ids).values_list("pk", "project_name"))
        if origin_project_ids
        else {}
    )
    outgoing_plans = {}
    if ids:
        for plan in (
            PersonnelArrangement.objects.select_related("project")
            .filter(person_id__in=ids)
            .filter(
                Q(kind="TRANSFER", status="CONFIRMED")
                | Q(kind="SECONDMENT", status__in=["CONFIRMED", "ACTIVE"])
            )
            .order_by(Case(When(status="ACTIVE", then=0), default=1), "starts_on", "pk")
        ):
            outgoing_plans.setdefault(plan.person_id, plan)
    rest_managers = {}
    if ids:
        for period in (
            covering_day(
                PersonnelManagementPeriod.objects.filter(
                    person_id__in=ids,
                    superseded_at__isnull=True,
                    evidence__verified=True,
                    evidence__source_system=REST_EVIDENCE_SOURCE,
                ),
                today,
            )
            .only("person_id", "manager_id")
            .order_by("-starts_on", "-pk")
        ):
            rest_managers.setdefault(period.person_id, period.manager_id)
    people = defaultdict(list)
    projects_by_person = defaultdict(list)
    for pid, person_ids in members.items():
        for person_id in person_ids:
            projects_by_person[person_id].append(pid)
    for person in (
        Person.objects.filter(pk__in=ids)
        .exclude(employment_status="LEFT")
        .exclude(status="INACTIVE")
        .select_related("manager")
        .only(
            "name",
            "employee_no",
            "employment_type",
            "status",
            "employment_status",
            "manager_id",
            "manager__person_id",
            "manager__name",
        )
        .order_by("employee_no", "pk")
    ):
        for pid in projects_by_person[person.pk]:
            people[pid].append(person)
    for pid in project_ids:
        project = projects[pid]
        for person in people[pid]:
            manager, release = person.manager, releases.get(person.pk)
            classification = scheduling_classification(person)
            if classification == "UNKNOWN":
                reason = "EMPLOYMENT_TYPE_UNMAPPED"
            elif manager is None:
                reason = "NO_MANAGER"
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
                pid,
                project["name"],
                manager,
                "PERSON",
                status,
                f"p:{pid}:{person.pk}",
                project_code=project["project_code"],
                relation="BORROWED" if loan else "OWN",
                classification=classification,
                classification_reason=reason,
            )
            if loan:
                # 借入行带上借调本身，借入项目的 PM 或 PA 可直接归还。
                source = source_dict(loan.source)
                origin_pid = source.get("original_project_id")
                row.update(
                    arrangement_id=loan.pk,
                    version=loan.version,
                    starts_on=loan.starts_on,
                    ends_on=loan.ends_on,
                    origin_project_name=origin_project_names.get(origin_pid, ""),
                    **loan_return_fields(loan, today),
                )
                if loan.status == "ACTIVE" and "return" in project["actions"]:
                    row["actions"] = ["return"]
            else:
                outgoing = outgoing_plans.get(person.pk)
                if outgoing is not None:
                    row.update(
                        confirmed_plan_kind=outgoing.kind,
                        confirmed_plan_status=outgoing.status,
                        confirmed_plan_project_name=outgoing.project.project_name,
                        confirmed_plan_starts_on=outgoing.starts_on,
                        confirmed_plan_ends_on=outgoing.ends_on,
                    )
                rights = project["actions"]
                employed = person.status == "ACTIVE" and person.employment_status == "EMPLOYED"
                if manager and manager.pk == project["pm_id"]:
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
                if (
                    manager
                    and not (release and release.project_id == pid)
                    and employed
                    and classification == "INTERN"
                    and "leave" in rights
                    and rest_managers.get(person.pk, manager.pk) == project["pm_id"]
                ):
                    row["actions"] = ["rest"]
            yield row


def _can_cancel_history(actor, plan):
    try:
        authorize_historical_cancel(actor, plan, plan.manager_id)
    except (PermissionDenied, SchedulingVerificationRequired):
        return False
    return True


def _requests(
    actor,
    projects,
    todos,
    ids,
    *,
    rest=False,
    arrangement_id=None,
    project_filter=None,
    todo=None,
    select_all=False,
):
    tasks = {t["arrangement_id"]: t for t in todos if t.get("arrangement_id")}
    visible = Q(project_id__in=ids) | Q(pk__in=tasks)
    if not rest:
        visible |= Q(source__original_project_id__in=list(ids)) & ~Q(status="PENDING")
    else:
        visible |= Q(
            kind="SECONDMENT",
            leave_record__isnull=False,
            source__original_project_id__in=list(ids),
        ) & ~Q(status="PENDING")
    kind_filter = (
        Q(kind__in=["LEAVE", "EXTRACT"]) | Q(kind="SECONDMENT", leave_record__isnull=False)
        if rest
        else Q(kind__in=["TRANSFER", "SECONDMENT"])
    )
    if arrangement_id:
        kind_filter |= Q(kind="RELEASE")
    historical_requester = Q(
        manager_id=active_person_id(actor), source__has_key="historical_evidence", status="PENDING"
    )
    if project_filter:
        historical_requester &= Q(project_id=project_filter)
    if not rest:
        visible |= historical_requester
    plans = _plans().filter(visible).filter(kind_filter)
    if arrangement_id:
        plans = plans.filter(pk=arrangement_id)
    pending = {
        task["arrangement_id"]: _REQUEST_TODOS[task["kind"]]
        for task in todos
        if task["kind"] in _REQUEST_TODOS
    }
    if todo:
        plans = plans.filter(pk__in=[pk for pk, kind in pending.items() if kind == todo])
    order = [Case(When(pk__in=pending, then=0), default=1)] if pending and not rest else []
    ordered_plans = list(plans.order_by(*order, "-pk"))
    claimed_leave_ids = (
        set(
            PersonnelArrangement.objects.filter(
                leave_record_id__in=[p.pk for p in ordered_plans if p.kind == "LEAVE"],
                occupies_leave=True,
            ).values_list("leave_record_id", flat=True)
        )
        if ordered_plans
        else set()
    )
    for plan in ordered_plans:
        row = _plan_row(plan)
        plan_source = source_dict(plan.source)
        needs_history_access = (
            plan.project_id not in ids
            and plan.pk not in tasks
            and (plan.status == "PENDING" or plan_source.get("original_project_id") not in ids)
        )
        historical_cancel = False
        if row["historical"] and plan.status in {"PENDING", "CONFIRMED"}:
            if needs_history_access or select_all:
                historical_cancel = _can_cancel_history(actor, plan)
            elif plan.kind in {"TRANSFER", "SECONDMENT"}:
                # Visibility is already proven. Recheck the cancel action only on returned rows.
                row["_history_cancel"] = plan
        if needs_history_access and not historical_cancel:
            continue
        rights = projects.get(plan.project_id, {}).get("actions", [])
        if plan.kind == "RELEASE" and plan.status == "PUBLISHED" and "release" in rights:
            row["actions"] = ["withdraw", "release_date"]
        suffix = "transfer" if plan.kind == "TRANSFER" else "loan"
        related_pids = {plan.project_id}
        if plan.kind in {"TRANSFER", "SECONDMENT"}:
            original_pm_id = plan_source.get("original_pm_id")
            if type(original_pm_id) is int:
                row["_original_pm_id"] = original_pm_id
            orig_pid = plan_source.get("original_project_id")
            if (
                not rest
                and plan.status != "PENDING"
                and type(orig_pid) is int
                and orig_pid in projects
            ):
                related_pids.add(orig_pid)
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
                related_pids.add(t["project_id"])
                row["actions"].append(
                    "decide_" + ("backfill_" if row["historical"] else "") + suffix
                )
        elif plan.kind == "LEAVE":
            owner_pm_matches = projects.get(plan.project_id, {}).get("pm_id") == plan.manager_id
            if (
                owner_pm_matches
                and effective_rest_mode(plan) == "PLANNED"
                and plan.status in {"CONFIRMED", "ACTIVE"}
                and plan.restored_on is None
                and plan.pk not in claimed_leave_ids
                and ("leave" in rights or "change" in rights)
            ):
                row["actions"] = (
                    ["edit_rest", "cancel_rest", "convert_rest_direct"]
                    if plan.status == "CONFIRMED"
                    else ["edit_rest", "recall_rest", "convert_rest_direct"]
                )
            elif (
                owner_pm_matches
                and plan.status == "CONFIRMED"
                and "change" in rights
                and plan.pk not in claimed_leave_ids
            ):
                row["actions"].append("cancel_rest")
        elif plan.status == "CONFIRMED" and plan.kind == "EXTRACT" and "change" in rights:
            row["actions"].append("cancel_claim")
        row["_related_project_ids"] = related_pids
        yield row


def _format_hours(total):
    if total is None or total <= 0:
        return ""
    text = format(total.normalize(), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _case_metrics(result, person):
    unresolved = 0
    total_hours = Decimal(0)
    has_hours = False
    source_emp_nos = []
    if "_findings" in result:
        for obs, _, resolved, _ in result["_findings"]:
            if resolved:
                continue
            unresolved += 1
            raw_hours = getattr(obs, "attendance_hours_value", None)
            if raw_hours is not None:
                with suppress(InvalidOperation):
                    total_hours += Decimal(str(raw_hours))
                    has_hours = True
            source_emp_nos.append(str(getattr(obs, "source_employee_no_value", "") or "").strip())
    else:
        for detail in result.get("details", []):
            if detail.get("resolved"):
                continue
            unresolved += 1
            raw_hours = detail.get("attendance_hours")
            if raw_hours is not None:
                with suppress(InvalidOperation):
                    total_hours += Decimal(str(raw_hours))
                    has_hours = True
            source_emp_nos.append(str(detail.get("source_employee_no") or "").strip())
    reason_detail = ""
    if result["reason"] == "IDENTITY_UNVERIFIED" and source_emp_nos:
        if all(not emp for emp in source_emp_nos):
            reason_detail = "EMPLOYEE_NO_MISSING"
        elif person is None or any(
            emp and emp != (person.employee_no or "") for emp in source_emp_nos
        ):
            reason_detail = "EMPLOYEE_NO_MISMATCH"
    return unresolved, (_format_hours(total_hours) if has_hours else ""), reason_detail


def _case_rows(results, tasks):
    people = Person.objects.only("name", "employee_no").in_bulk(
        {pk for result in results for pk in (result["person_id"], result["using_pm_id"]) if pk}
    )
    projects = Project.objects.only("project_name", "project_code").in_bulk(
        {r["project_id"] for r in results}
    )
    for result in results:
        project = projects[result["project_id"]]
        person = people.get(result["person_id"])
        unresolved_count, unresolved_hours, reason_detail = _case_metrics(result, person)
        row = _base(
            person,
            result["project_id"],
            project.project_name,
            people.get(result["using_pm_id"]),
            "CASE",
            result["status"],
            f"c:{result['case_id']}",
            project_code=project.project_code,
            case_id=result["case_id"],
            starts_on=result["starts_on"],
            ends_on=result["ends_on"],
            reason=result["reason"],
            reason_detail=reason_detail,
            unresolved_count=unresolved_count,
            unresolved_hours=unresolved_hours,
            pending_request_ids=result.get("pending_ids", []),
            _review=result,
        )
        if result["reason"] == "UNCOVERED" and result["case_id"] in tasks:
            if "_findings" in result:
                uncovered = any(
                    not resolved and not pending for _, _, resolved, pending in result["_findings"]
                )
            else:
                uncovered = any(not d["resolved"] and not d["pending"] for d in result["details"])
            if uncovered:
                row["actions"] = ["backfill"]
        yield row


def _source_sync_status(project_ids, projects):
    if not project_ids:
        return None
    jobs = (
        ProjectOutputSyncJob.objects.filter(
            project_id__in=project_ids,
            status__in=["SUCCEEDED", "PARTIAL", "FAILED"],
        )
        .order_by("project_id", "status", F("finished_at").desc(nulls_last=True), "-pk")
        .distinct("project_id", "status")
        .values("project_id", "status", "finished_at", "error_code")
    )
    latest_success_by_project = {}
    latest_failed_by_project = {}
    overall_success = None
    for job in jobs:
        pid = job["project_id"]
        finished = job["finished_at"]
        if job["status"] in {"SUCCEEDED", "PARTIAL"}:
            previous = latest_success_by_project.get(pid)
            if finished and (previous is None or finished > previous):
                latest_success_by_project[pid] = finished
            if finished and (overall_success is None or finished > overall_success):
                overall_success = finished
        else:
            latest_failed_by_project[pid] = job
    failed_names = []
    latest_failed_at = None
    latest_error_code = None
    for pid, job in latest_failed_by_project.items():
        success_at = latest_success_by_project.get(pid)
        failed_at = job["finished_at"]
        if success_at is not None and failed_at is not None and failed_at <= success_at:
            continue
        failed_names.append(projects[pid]["name"] if pid in projects else f"项目#{pid}")
        if failed_at and (latest_failed_at is None or failed_at > latest_failed_at):
            latest_failed_at = failed_at
            latest_error_code = job["error_code"] or "SYNC_FAILED"
        elif latest_error_code is None:
            latest_error_code = job["error_code"] or "SYNC_FAILED"
    if overall_success is None and not failed_names:
        return None
    return {
        "last_success_at": overall_success.isoformat() if overall_success else None,
        "latest_failed_at": latest_failed_at.isoformat() if latest_failed_at else None,
        "latest_error_code": latest_error_code,
        "failed_project_names": sorted(set(failed_names)) or None,
    }


def _group_reviews(rows, matches, managers, row_key):
    groups = {}
    scope = set()
    for row in rows:
        key = case_group_key(row["person_id"], row["reason"], row["case_id"])
        if row_key and row_key != key:
            continue
        scope.add(key)
        if row["manager_id"]:
            managers.add((row["manager_id"], row["manager_name"]))
        if not matches(row):
            continue
        if key == row["key"]:
            groups[key] = row
        else:
            if key not in groups:
                groups[key] = {**row, "key": key, "_members": []}
            groups[key]["_members"].append(row)
    if row_key and not scope:
        raise HttpError(404, "核实记录已失效")
    return list(groups.values()), len(scope)


def _complete_review_page(items):
    complete_case_histories(
        [
            member["_review"]
            for row in items
            for member in row.get("_members", [row])
            if "_findings" in member["_review"]
        ]
    )
    for row in items:
        members = row.pop("_members", None)
        if not members:
            _complete_case_row(row)
            continue
        row.pop("_review")
        parts = []
        active = {}
        for member in members:
            details = member["_review"]["details"]
            days = set()
            for detail in details:
                if detail["resolved"]:
                    continue
                day = detail["work_date"]
                days.add(day)
                # One Feishu punch generates an observation in each active project.
                key = day if row["reason"] == CLOCKIN_WITHOUT_OUTPUT else detail["evidence_id"]
                active[key] = detail
            parts.append(
                dict(
                    case_id=member["case_id"],
                    project_id=member["project_id"],
                    project_code=member["project_code"] or "",
                    project_name=member["project_name"],
                    manager_id=member["manager_id"],
                    manager_name=member["manager_name"],
                    work_dates=sorted(days),
                    details=details,
                )
            )
        row["case_parts"] = parts
        if len(parts) > 1:
            row["case_id"] = None
            row["starts_on"] = row["ends_on"] = None
        else:
            row["details"] = parts[0]["details"]
        row["unresolved_count"], row["unresolved_hours"], _ = _case_metrics(
            {"reason": row["reason"], "details": active.values()}, None
        )


def _complete_case_row(row):
    result = row.pop("_review")
    row["details"] = result["details"]
    if row["actions"]:
        uncovered = {
            date.fromisoformat(d["work_date"])
            for d in result["details"]
            if not d["resolved"] and not d["pending"]
        }
        choices = []
        works = (
            PersonnelArrangement.objects.filter(
                person_id=result["person_id"],
                manager_id=result["manager_id"],
            )
            .filter(
                Q(kind="WORK", status__in=["ACTIVE", "ENDED"])
                | Q(kind="LEAVE", rest_mode="PLANNED")
            )
            .exclude(project_id=result["project_id"])
        )
        for pid, name in works.values_list("project_id", "project__project_name").distinct():
            for day in uncovered:
                try:
                    _historical_origin(
                        result["person_id"],
                        pid,
                        (day, day),
                        allow_planned_rest_intern=True,
                    )
                except (SchedulingVerificationRequired, SchedulingConflict):
                    continue
                choices.append(dict(id=pid, name=name))
                break
        row["origin_choices"] = choices


def _reviews(actor, project_ids, tasks):
    by_project = defaultdict(list)
    cases = PersonnelOutputCase.objects.filter(project_id__in=project_ids, closed_at__isnull=True)
    for case in review_cases(cases):
        result = _case_result(case, defer_history=True)
        if result["status"] != "CLOSED":
            by_project[case.project_id].append(result)
    reviews = [row for pid in project_ids for row in by_project[pid]]
    for task in tasks:
        if task.get("case_id") and task["project_id"] not in project_ids:
            reviews.append(
                personnel_output_case(actor, project_id=task["project_id"], case_id=task["case_id"])
            )
    return reviews


def _workspace_review_count(actor, projects, tasks):
    from .personnel_reconciliation import (
        NON_COVERAGE_CASE_REASONS,
        current_case_observations,
        output_case_state,
        visible_output_case,
    )

    known_open = set()
    assigned_elsewhere = 0
    for task in tasks:
        if "case_id" not in task:
            continue
        if task["project_id"] not in projects:
            # A former PM must still pass the historical project and per-day evidence checks.
            visible_output_case(actor, project_id=task["project_id"], case_id=task["case_id"])
            assigned_elsewhere += 1
        elif task["reason"] not in NON_COVERAGE_CASE_REASONS:
            known_open.add(task["case_id"])

    remaining = PersonnelOutputCase.objects.filter(
        project_id__in=projects, closed_at__isnull=True
    ).exclude(pk__in=known_open)
    cases = list(current_case_observations(remaining))
    preload_clockin_rows(cases)
    return (
        len(known_open)
        + assigned_elsewhere
        + len(
            {
                case_group_key(case.person_id, case.reason, case.pk)
                for case in cases
                if output_case_state(case, pending=False) != "CLOSED"
            }
        )
    )


@authorization_read_scope
def scheduling_workspace(actor):
    projects = _projects(actor)
    tasks = personnel_schedule_todos(actor, category="workspace")
    assigned = [t["arrangement_id"] for t in tasks if t.get("arrangement_id")]
    pending = PersonnelArrangement.objects.filter(
        Q(project_id__in=projects) | Q(pk__in=assigned),
        kind__in=["TRANSFER", "SECONDMENT"],
        status="PENDING",
    )
    read_project = next(iter(projects), None)
    person_id = active_person_id(actor)
    read_scope = business_authorization_summary(actor)["scopes"].get(
        "annotation.read_personnel_schedule", "none"
    )
    returns = (
        sum(1 for _ in _return_todos(actor, person_id, counts_only=True))
        if person_id and read_scope != "all_except_self"
        else 0
    )
    todo_confirm = sum(1 for t in tasks if t["kind"] == "PERSONNEL_CONFIRM")
    backfill = sum(1 for t in tasks if t["kind"] == "PERSONNEL_BACKFILL")
    coordination = sum(1 for t in tasks if t["kind"] == "PERSONNEL_COORDINATE")
    return dict(
        projects=list(projects.values()),
        can_handle_assigned=any(
            t["kind"] in {"PERSONNEL_CONFIRM", "PERSONNEL_BACKFILL"} for t in tasks
        ),
        fulltime=len(available_personnel_releases(actor, project_id=read_project))
        if projects
        else 0,
        # Only active public leaves count. The tracking rows added by _public are already claimed.
        interns=len(available_intern_rests(actor, project_id=read_project)) if projects else 0,
        confirm=pending.count(),
        reviews=_workspace_review_count(actor, projects, tasks),
        todo_confirm=todo_confirm,
        backfill=backfill,
        returns=returns,
        coordination=coordination,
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
    elif plan.kind == "LEAVE" and plan.status in {"ACTIVE", "CLAIMED"}:
        today = schedule_today()
        end_day = max(plan.starts_on, today)
        obs = list(
            PersonnelOutputObservation.objects.filter(
                person_id=plan.person_id,
                work_date__gte=plan.starts_on,
                work_date__lte=end_day,
                current=True,
                reason="",
                evidence__verified=True,
                project_id__in=projects,
            ).values_list("work_date", "project_id")
        )
        if not obs:
            return {
                "work_date": end_day,
                "status": "NEEDS_VERIFICATION",
                "projects": [],
            }
        latest_day = max(d for d, _ in obs)
        actual = sorted({pid for d, pid in obs if d == latest_day})
        return {
            "work_date": latest_day,
            "status": "ACTUAL_ATTENDANCE",
            "projects": [{"id": pk, "name": projects[pk]["name"]} for pk in actual],
        }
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
        "starts_on",
        "ends_on",
        "restored_on",
        "planned_restoration",
        "planned_ends_on",
        "planned_rest_ends_on",
        "actual_returned_on",
        "return_mode",
        "rest_mode",
        "resolution_kind",
        "loan_subtype",
        "decided_at",
        "confirmed_at",
        "status",
        "project_id",
        "represented_pm_id",
        "decision_reason",
    }

    events = list(
        business_operations_for_object(
            actor=actor, object_type="personnel_schedule", object_id=row["arrangement_id"]
        )
        .filter(after__arrangement_id=row["arrangement_id"], after__person_id=row["person_id"])
        .select_related("actor__userpersonlink__person")
    )
    pm_ids = {
        int(value)
        for event in events
        for mapping in (event.before, event.after)
        if isinstance(mapping, dict)
        and (value := mapping.get("represented_pm_id")) is not None
        and str(value).isdigit()
    }
    pm_names = (
        dict(Person.objects.filter(pk__in=pm_ids).values_list("pk", "name")) if pm_ids else {}
    )
    project_ids = {
        int(value)
        for event in events
        for mapping in (event.before, event.after)
        if isinstance(mapping, dict)
        and (value := mapping.get("project_id")) is not None
        and str(value).isdigit()
    }
    project_names = (
        dict(Project.objects.filter(pk__in=project_ids).values_list("pk", "project_name"))
        if project_ids
        else {}
    )

    def snapshot(values):
        out = {}
        for k, v in values.items():
            if k in fields and v is not None:
                if k == "represented_pm_id" and str(v).isdigit() and int(v) in pm_names:
                    out[k] = pm_names[int(v)]
                elif k == "project_id":
                    if str(v).isdigit() and int(v) in project_names:
                        out["project_name"] = project_names[int(v)]
                else:
                    out[k] = str(v)
        return out

    return [
        dict(
            action=event.action.removeprefix("personnel_schedule."),
            actor_name=actor_name(event.actor),
            recorded_at=event.created_at.astimezone(BUSINESS_ZONE).isoformat(),
            before=snapshot(event.before),
            after=snapshot(event.after),
        )
        for event in events
    ]


# 申请记录与待办中心共用同一份待办投影，按待办筛选的条数与待办计数一致。
_REQUEST_TODOS = {"PERSONNEL_CONFIRM": "confirm", "PERSONNEL_RETURN": "return"}
_STANDARD_EDUCATIONS = ("大专", "成人本科", "本科", "硕士研究生", "博士研究生")
_ABILITY_TAG_SPLIT_RE = re.compile(r"[,，;；、\n\r]+")


@authorization_read_scope
def scheduling_rows(
    actor,
    *,
    view,
    project_id=None,
    project_ids=None,
    arrangement_id=None,
    case_id=None,
    digest_id=None,
    row_key="",
    search="",
    project_search="",
    manager_id=None,
    manager_ids=None,
    classification="",
    classifications=None,
    relation="",
    relations=None,
    status="",
    statuses=None,
    ability_tags=None,
    educations=None,
    major="",
    majors=None,
    starts_from=None,
    starts_to=None,
    availability="",
    availabilities=None,
    todo=None,
    offset=0,
    limit=20,
    select_all=False,
):
    if todo and view != "requests":
        raise HttpError(422, "待我处理筛选仅适用于申请记录")
    if digest_id and (view != "cases" or case_id or arrangement_id):
        raise HttpError(422, "日报仅支持待核实列表")
    projects = _projects(actor, project_id=project_id if view == "roster" else None)
    ids = [project_id] if project_id else list(projects)
    tasks = []
    if digest_id:
        results = digest_reviews(actor, digest_id, project_id)
    elif view == "cases" and arrangement_id:
        tasks = personnel_schedule_todos(actor)
    elif view in {"requests", "cases"}:
        tasks = personnel_schedule_todos(actor, category=view)
    elif view == "rests" and arrangement_id:
        # A deep link can address an arrangement owned by a different project.
        tasks = personnel_schedule_todos(actor, category="requests")
    if project_id:
        tasks = [t for t in tasks if t["project_id"] == project_id]
    if view == "history":
        result = history_rows(
            actor,
            projects,
            project_id=project_id,
            project_ids=project_ids,
            arrangement_id=arrangement_id,
            row_key=row_key,
            search=search,
            project_search=project_search,
            manager_id=manager_id,
            manager_ids=manager_ids,
            status=status,
            statuses=statuses,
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
    if digest_id:
        ids = {result["project_id"] for result in results}
    elif case_id and view == "cases":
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
        rows = list(_case_rows(results, relevant))
    elif view in {"requests", "rests"}:
        rows = list(
            _requests(
                actor,
                projects,
                tasks,
                ids,
                rest=view == "rests",
                arrangement_id=arrangement_id,
                project_filter=project_id,
                todo=todo,
                select_all=select_all,
            )
        )
    elif view in {"fulltime", "intern"}:
        rows = _public(actor, view, project_id, projects)
    elif view == "roster":
        rows = list(_roster(projects, ids))
    else:
        raise HttpError(422, "未知人员列表")
    is_list_view = view in {"roster", "fulltime", "intern"}
    group_cases = view == "cases" and not case_id and not row_key.startswith("c:")
    if arrangement_id or (row_key and not group_cases):
        rows = [
            r
            for r in rows
            if (not arrangement_id or r.get("arrangement_id") == arrangement_id)
            and (not row_key or r["key"] == row_key)
        ]
        if not rows:
            raise HttpError(404, "安排已失效")
    if is_list_view:
        backgrounds = hr_services.project_people_staffing_backgrounds(
            {r["person_id"] for r in rows if r.get("person_id")}
        )
        for row in rows:
            bg = backgrounds.get(row.get("person_id"))
            row["education"] = bg["education"] if bg else None
            row["major"] = bg["major"] if bg else None
            row["ability_tags"] = list(bg["ability_tags"]) if bg else []
    observed_projects = (
        {}
        if view in {"intern", "fulltime"}
        else {
            p["id"]: dict(
                id=p["id"],
                name=p["name"],
                project_code=p.get("project_code") or None,
                current=bool(p.get("current", True)),
            )
            for p in projects.values()
        }
    )
    for row in rows:
        pid = row.get("project_id")
        if pid and pid not in observed_projects:
            observed_projects[pid] = dict(
                id=pid,
                name=row.get("project_name") or "",
                project_code=row.get("project_code") or None,
                current=True,
            )
    project_id_set = set(project_ids or ())
    manager_id_set = {*(manager_ids or ()), *([manager_id] if manager_id else ())}
    classification_set = {
        token
        for raw in [*(classifications or []), classification]
        if isinstance(raw, str) and (token := raw.strip())
    }
    relation_set = {
        token
        for raw in [*(relations or []), relation]
        if isinstance(raw, str) and (token := raw.strip())
    }
    status_set = {
        token
        for raw in [*(statuses or []), status]
        if isinstance(raw, str) and (token := raw.strip())
    }
    availability_set = {
        token
        for raw in [*(availabilities or []), availability]
        if isinstance(raw, str) and (token := raw.strip())
    }
    ability_tag_terms = (
        {
            token.casefold()
            for raw in (ability_tags or [])
            for part in _ABILITY_TAG_SPLIT_RE.split(str(raw))
            if (token := part.strip())
        }
        if is_list_view and ability_tags
        else set()
    )
    education_terms = (
        {
            token.casefold()
            for raw in (educations or [])
            if isinstance(raw, str) and (token := raw.strip())
        }
        if is_list_view and educations
        else set()
    )
    major_terms = (
        [
            token.casefold()
            for raw in [*(majors or []), major]
            if isinstance(raw, str) and (token := raw.strip())
        ]
        if is_list_view
        else []
    )
    terms = [v.casefold() for v in re.split(r"[\s,，;；、]+", search) if v]
    project_term = project_search.strip().casefold()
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
            and (
                not project_id_set
                or bool((row.get("_related_project_ids") or {row["project_id"]}) & project_id_set)
            )
            and (
                not project_term
                or project_term in (row["project_name"] or "").casefold()
                or project_term in (row.get("project_code") or "").casefold()
            )
            and (not manager_id_set or row["manager_id"] in manager_id_set)
            and (not classification_set or (row.get("classification") or "") in classification_set)
            and (not relation_set or (row.get("relation") or "") in relation_set)
            and (not status_set or row["status"] in status_set)
            and (
                not ability_tag_terms
                or any(
                    tag.casefold() in ability_tag_terms for tag in (row.get("ability_tags") or ())
                )
            )
            and (not education_terms or (row.get("education") or "").casefold() in education_terms)
            and (
                not major_terms
                or any(term in (row.get("major") or "").casefold() for term in major_terms)
            )
            and (not starts_from or start and start >= str(starts_from))
            and (not starts_to or start and start <= str(starts_to))
            and (
                not availability_set
                or (
                    bool(start)
                    and any(
                        (start <= today) if avail == "now" else (start > today)
                        for avail in availability_set
                    )
                )
            )
        )

    # A work-experience hit lists each pool person once, at their first matching row.
    summary_hits = {}
    if pool_search:
        for row in rows:
            if row.get("workExperienceMatch") and matches(row):
                summary_hits.setdefault(row["person_id"], row)
    managers = set()
    observed_educations = set()
    observed_ability_tags = set()
    observed_majors = set()
    if group_cases:
        rows, review_scope = _group_reviews(rows, matches, managers, row_key)
    unique = {}
    items = []
    total = 0
    scope_people = set()
    scope_count = 0
    for row in rows:
        if view == "roster" and not project_id:
            scope_people.add(row["person_id"])
        else:
            scope_count += 1
        if row["manager_id"]:
            managers.add((row["manager_id"], row["manager_name"]))
        if is_list_view:
            if row.get("education"):
                observed_educations.add(row["education"])
            if major_val := (row.get("major") or "").strip():
                observed_majors.add(major_val)
            for tag in row.get("ability_tags") or ():
                observed_ability_tags.add(tag)
        if not group_cases and not matches(row):
            continue
        if summary_hits.get(row["person_id"], row) is not row:
            continue
        if view == "roster" and not project_id:
            priority = (
                not bool(row["actions"]),
                not bool(row.get("arrangement_id")),
                row["project_id"],
            )
            previous = unique.get(row["person_id"])
            if previous is None or priority < previous[0]:
                unique[row["person_id"]] = (priority, row)
            continue
        if select_all:
            if not row["actions"]:
                continue
            items.append(row)
        elif offset <= total < offset + limit:
            items.append(row)
        total += 1
    scope_total = len(scope_people) if (view == "roster" and not project_id) else scope_count
    if group_cases:
        scope_total = review_scope
    if unique:
        ordered = sorted(
            (row for _, row in unique.values() if not select_all or row["actions"]),
            key=lambda r: (r["employee_no"], r["person_id"]),
        )
        total = len(ordered)
        items = ordered if select_all else ordered[offset : offset + limit]
    for row in items:
        row.pop("_related_project_ids", None)
    confirmed_candidates = {
        row["arrangement_id"]: row
        for row in items
        if row.get("arrangement_id")
        and row.get("status") == "CONFIRMED"
        and row.get("kind") in {"TRANSFER", "EXTRACT"}
    }
    if confirmed_candidates:
        for exec_row in PersonnelScheduleExecution.objects.filter(
            operation__in=("transfer", "resume_rest"),
            subject_id__in=confirmed_candidates.keys(),
            status="BLOCKED",
        ).exclude(error_code=""):
            target_row = confirmed_candidates.get(exec_row.subject_id)
            expected_op = "transfer" if target_row["kind"] == "TRANSFER" else "resume_rest"
            if exec_row.operation == expected_op and exec_row.version == target_row.get("version"):
                target_row["blocked_error_code"] = exec_row.error_code
    if arrangement_id or row_key:
        for row in items:
            if row.get("arrangement_id") and (
                row["project_id"] in projects or row.get("action_project_id")
            ):
                row["timeline"] = _audit_timeline(actor, row)
            if view in {"requests", "rests"} and row["kind"] in {"TRANSFER", "LEAVE", "EXTRACT"}:
                row["output_check"] = _output_check(row["arrangement_id"], projects)
    if view == "requests":
        names = dict(
            Person.objects.filter(
                pk__in={row["_original_pm_id"] for row in items if "_original_pm_id" in row}
            ).values_list("pk", "name")
        )
        for row in items:
            plan = row.pop("_history_cancel", None)
            if plan and _can_cancel_history(actor, plan):
                action = "cancel_transfer" if plan.kind == "TRANSFER" else "cancel_loan"
                row["actions"].insert(0, action)
            if "_original_pm_id" in row:
                row["original_pm_name"] = names.get(row.pop("_original_pm_id"))
    source_sync = None
    if view == "cases":
        _complete_review_page(items)
        # Keep the digest or single-project scope even when a multiselect filter is present.
        sync_project_ids = set(ids)
        if project_id_set:
            sync_project_ids.intersection_update(project_id_set)
        if project_term:
            sync_project_ids = {
                pid
                for pid in sync_project_ids
                if pid in observed_projects
                and (
                    project_term in observed_projects[pid]["name"].casefold()
                    or project_term in (observed_projects[pid]["project_code"] or "").casefold()
                )
            }
        source_sync = _source_sync_status(sync_project_ids, projects)
    if view in {"intern", "rests"}:
        _add_rest_summaries(
            [r for r in items if r["kind"] in {"LEAVE", "EXTRACT", "SECONDMENT"}],
            projects,
        )
    project_options = sorted(
        observed_projects.values(),
        key=lambda p: (not p["current"], p["name"], p["id"]),
    )
    education_options = (
        [
            *_STANDARD_EDUCATIONS,
            *sorted(observed_educations - set(_STANDARD_EDUCATIONS)),
        ]
        if is_list_view
        else []
    )
    ability_tag_options = sorted(observed_ability_tags) if is_list_view else []
    major_options = sorted(observed_majors) if is_list_view else []
    return dict(
        total=total,
        scope_total=scope_total,
        items=items,
        managers=[
            dict(id=pk, name=name) for pk, name in sorted(managers, key=lambda pair: pair[1])
        ],
        project_options=project_options,
        education_options=education_options,
        ability_tag_options=ability_tag_options,
        major_options=major_options,
        source_sync=source_sync,
    )
