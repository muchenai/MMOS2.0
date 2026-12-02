from datetime import date

from django.core.exceptions import PermissionDenied
from django.db.models import Exists, OuterRef, Q, Subquery

from modules.iam.services import (
    active_person_id,
    business_authorization_summary,
    business_permission_scope,
)

from ..models import (
    PersonnelArrangement,
    PersonnelOutputCase,
    PersonnelOutputObservation,
    PersonnelScheduleItem,
    Project,
    SchedulingProjectManagerPeriod,
)
from ..project_roles import operator_filter
from .personnel_loans import _authorize_historical_project
from .personnel_reconciliation import (
    CROSS_PROJECT_HOURS,
    current_case_observations,
    current_hours_case_rows,
    output_case_state,
)
from .personnel_routing import with_live_routes
from .personnel_scheduling import SchedulingVerificationRequired
from .personnel_scheduling_access import active_schedule_actor
from .personnel_scheduling_state import day_start, schedule_today

COORDINATION_PERMISSIONS = (
    "annotation.view_project",
    "annotation.read_personnel_schedule",
    "annotation.confirm_personnel_schedule",
)


def coordination_allowed(actor):
    return all(business_permission_scope(actor, key) == "all" for key in COORDINATION_PERMISSIONS)


def schedule_target(*, case_id=None, arrangement_id=None, project_id=None, intern=False, view=""):
    """记录类页签统一在在项人员页；调休记录用 view=rests 打开。"""
    key, value = ("case_id", case_id) if case_id else ("arrangement_id", arrangement_id)
    view = "rests" if intern else view
    query = (f"view={view}&" if view else "") + f"{key}={value}"
    return f"/project-people?{query}" + (f"&project_id={project_id}" if project_id else "")


def _schedule_todos(actor, *, counts_only, authorization=None, category=None):
    actor = active_schedule_actor(actor)
    # A caller's request snapshot already resolved this user's person link the same way.
    person_id = authorization["person_id"] if authorization is not None else active_person_id(actor)
    if not person_id:
        return
    yield from _arrangement_todos(
        actor,
        person_id,
        counts_only=counts_only,
        include_plans=category != "cases",
        include_cases=category != "requests",
        workspace=category == "workspace",
    )
    if category not in {"cases", "workspace"}:
        yield from _return_todos(actor, person_id, counts_only=counts_only)


def _return_todos(actor, person_id, *, counts_only):
    """短期使用到期不自动结束；借入项目的 PM 或其 PA 收到归还待办，直到归还。"""
    loans = list(
        PersonnelArrangement.objects.filter(
            ~Q(source__has_key="historical_evidence"),
            kind="SECONDMENT",
            status="ACTIVE",
            ends_on__lt=schedule_today(),
            project__in=Project.objects.filter(operator_filter(person_id), pm_id__isnull=False),
        )
        .select_related("project")
        .order_by("pk")
    )
    # The return grant is a full uncached IAM evaluation; only overdue loans need it.
    if not loans or business_authorization_summary(actor)["scopes"].get(
        "annotation.return_personnel_schedule"
    ) not in {"self", "all"}:
        return
    for loan in loans:
        if counts_only:
            yield "PERSONNEL_RETURN"
            continue
        yield dict(
            kind="PERSONNEL_RETURN",
            title="短期使用已到期待归还",
            arrangement_id=loan.pk,
            person_id=loan.person_id,
            project_id=loan.project_id,
            represented_pm_id=loan.project.pm_id,
            version=loan.version,
            created_at=day_start(loan.ends_on + date.resolution),
            target_url=schedule_target(
                arrangement_id=loan.pk, project_id=loan.project_id, view="requests"
            ),
        )


def _arrangement_todos(
    actor, person_id, *, counts_only, include_cases=True, include_plans=True, workspace=False
):
    plans = PersonnelArrangement.objects.filter(
        status="PENDING", kind__in=["SECONDMENT", "TRANSFER"]
    )
    cases = PersonnelOutputCase.objects.filter(closed_at__isnull=True)
    if not include_plans:
        plans = plans.none()
    if not include_cases:
        cases = cases.none()
    if not plans.exists() and not cases.exists():
        return
    scopes = business_authorization_summary(actor)["scopes"]
    coord = all(scopes.get(key) == "all" for key in COORDINATION_PERMISSIONS)
    projects = Project.objects.filter(operator_filter(person_id))
    backfill = Q(reason="UNCOVERED", using_pm_id__isnull=False, manager_id__isnull=False)
    historical = Q(source__has_key="historical_evidence")
    can_confirm = include_plans and scopes.get("annotation.confirm_personnel_schedule") in {
        "self",
        "all",
    }
    if can_confirm:
        historical_side = Q(source__original_pm_id=person_id) | Q(
            source__original_project_id__in=list(projects.values_list("pk", flat=True))
        )
        permitted_routes = Q(handling_project_id__in=projects)
        if coord:
            permitted_routes |= Q(handling_project_id__isnull=True)
        plans = with_live_routes(plans).filter(
            (historical & historical_side) | (~historical & permitted_routes)
        )
    else:
        plans = plans.none()
    periods = SchedulingProjectManagerPeriod.objects.filter(
        project_id=OuterRef("project_id"),
        manager_id=OuterRef("using_pm_id"),
        superseded_at__isnull=True,
        evidence__verified=True,
        starts_on__lte=OuterRef("ends_on"),
    ).filter(Q(ends_on__isnull=True) | Q(ends_on__gte=OuterRef("starts_on")))
    allowed_cases = Q(pk__in=[])
    if include_cases and scopes.get("annotation.recheck_personnel_schedule") in {"self", "all"}:
        allowed_cases = (
            Q(using_pm_id=person_id)
            | Q(
                project_id__in=projects.filter(
                    role_assignments__role="PA", role_assignments__person_id=person_id
                )
            )
        ) & Exists(periods)
    coordination = ~backfill & ~Q(reason=CROSS_PROJECT_HOURS, using_pm_id__isnull=False)
    cases = cases.filter((coordination if coord else Q(pk__in=[])) | (backfill & allowed_cases))
    cases = current_case_observations(cases)
    if not counts_only and not workspace:
        cases = cases.annotate(
            first_observed_at=Subquery(
                PersonnelOutputObservation.objects.filter(cases=OuterRef("pk"))
                .order_by("pk")
                .values("evidence__created_at")[:1]
            )
        )
    plans = list(plans.order_by("pk"))
    created_at_by_request = {}
    if not counts_only and not workspace:
        request_item_ids = {
            source.get("request_item_id")
            for plan in plans
            for source in [plan.source]
            if source.get("request_item_id")
        }
        created_at_by_request = dict(
            PersonnelScheduleItem.objects.filter(pk__in=request_item_ids).values_list(
                "pk", "created_at"
            )
        )
    for plan in plans:
        source = plan.source
        project_id = source.get("original_project_id")
        if not project_id or not source.get("original_pm_id"):
            continue
        try:
            if "historical_evidence" in source:
                dates = (
                    plan.starts_on,
                    plan.ends_on or date.fromisoformat(source["verified_through"]),
                )
                pm = source["original_pm_id"]
                _authorize_historical_project(actor, project_id, pm, "confirm", dates)
            else:
                if plan.handling_project_id is None:
                    raise SchedulingVerificationRequired("HANDLING_PROJECT_UNVERIFIED")
                project_id, pm = plan.handling_project_id, plan.handling_pm_id
            kind, title = "PERSONNEL_CONFIRM", "人员调配待确认"
        except PermissionDenied:
            continue
        except SchedulingVerificationRequired:
            if not coord:
                continue
            kind, title, pm = "PERSONNEL_COORDINATE", "人员归属待协调", None
        if counts_only:
            yield kind
            continue
        if workspace:
            yield dict(kind=kind, arrangement_id=plan.pk)
            continue
        yield dict(
            kind=kind,
            title=title,
            arrangement_id=plan.pk,
            person_id=plan.person_id,
            project_id=project_id,
            represented_pm_id=pm,
            version=plan.version,
            created_at=created_at_by_request[source["request_item_id"]],
            historical="historical_evidence" in source,
            target_url=schedule_target(arrangement_id=plan.pk, project_id=project_id),
        )
    for case in cases.order_by("pk"):
        if case.using_pm_id and case.manager_id and case.reason == "UNCOVERED":
            try:
                for day in case.observations.values_list("work_date", flat=True).distinct():
                    _authorize_historical_project(
                        actor, case.project_id, case.using_pm_id, "recheck", (day, day)
                    )
            except (PermissionDenied, SchedulingVerificationRequired):
                continue
            kind, title = "PERSONNEL_BACKFILL", "实际用人待补办"
        elif coord:
            kind, title = "PERSONNEL_COORDINATE", "人员产出待核实"
        else:
            continue
        if case.reason == CROSS_PROJECT_HOURS:
            # Coordination follows the live person/day warning even before case links catch up.
            state = "OPEN" if current_hours_case_rows(case) else "CLOSED"
        else:
            state = output_case_state(case, pending=not (counts_only or workspace))
        if state != "CLOSED":
            if counts_only:
                yield kind
                continue
            if workspace:
                yield dict(
                    kind=kind, case_id=case.pk, project_id=case.project_id, reason=case.reason
                )
                continue
            yield dict(
                kind=kind,
                title=title,
                case_id=case.pk,
                project_id=case.project_id,
                person_id=case.person_id,
                represented_pm_id=case.using_pm_id,
                status=state,
                created_at=case.first_observed_at,
                target_url=schedule_target(case_id=case.pk, project_id=case.project_id),
            )


def personnel_schedule_todos(actor, *, category=None):
    return list(_schedule_todos(actor, counts_only=False, category=category))


def personnel_schedule_todo_counts(actor, *, authorization=None):
    counts = {"confirm": 0, "backfill": 0, "coordination": 0, "returns": 0}
    keys = {
        "PERSONNEL_CONFIRM": "confirm",
        "PERSONNEL_BACKFILL": "backfill",
        "PERSONNEL_COORDINATE": "coordination",
        "PERSONNEL_RETURN": "returns",
    }
    for kind in _schedule_todos(actor, counts_only=True, authorization=authorization):
        counts[keys[kind]] += 1
    return counts


def schedule_work_items(actor, search):
    rows = personnel_schedule_todos(actor)
    projects = Project.objects.in_bulk({row["project_id"] for row in rows})
    for row in rows:
        project = projects[row["project_id"]]
        if (
            search
            and search.casefold()
            not in " ".join([row["title"], project.project_name, project.project_code]).casefold()
        ):
            continue
        case_id = row.get("case_id")
        pk = case_id or row["arrangement_id"]
        # Negative display IDs keep the two live projections disjoint from persisted project work.
        yield dict(
            id=-(2 * pk + bool(case_id)),
            project_id=project.pk,
            project_code=project.project_code,
            project_name=project.project_name,
            kind=row["kind"],
            title=row["title"],
            status="OPEN",
            audience="PMO" if row["kind"] == "PERSONNEL_COORDINATE" else "PM",
            target_url=row["target_url"],
            created_at=row["created_at"],
            completed_at=None,
            error_code="",
            acceptance_task=False,
        )
