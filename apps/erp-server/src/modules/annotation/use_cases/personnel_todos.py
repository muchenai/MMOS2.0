from contextlib import suppress
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied
from django.db.models import Exists, F, OuterRef, Prefetch, Q, Subquery, prefetch_related_objects

from modules.hr.models import Person
from modules.iam.services import (
    active_person_id,
    active_user,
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
    DATA_QUALITY_CASE_REASONS,
    NON_COVERAGE_CASE_REASONS,
    case_group_key,
    current_anomaly_case_rows,
    current_case_observations,
    has_unrequested_output,
    output_case_state,
    preload_clockin_rows,
)
from .personnel_routing import with_live_routes
from .personnel_scheduling import SchedulingVerificationRequired
from .personnel_scheduling_access import active_schedule_actor
from .personnel_scheduling_state import BUSINESS_ZONE, day_start, schedule_today, source_dict

COORDINATION_PERMISSIONS = (
    "annotation.view_project",
    "annotation.read_personnel_schedule",
    "annotation.confirm_personnel_schedule",
)


def coordination_allowed(actor):
    return all(business_permission_scope(actor, key) == "all" for key in COORDINATION_PERMISSIONS)


def schedule_target(*, case_id=None, arrangement_id=None, project_id=None, intern=False, view=""):
    """记录类页签统一在在项人员页；调休记录用 view=rests 打开。"""
    view = "rests" if intern else view
    parts = []
    if view:
        parts.append(f"view={view}")
    if case_id:
        parts.append(f"case_id={case_id}")
    elif arrangement_id is not None or not view:
        parts.append(f"arrangement_id={arrangement_id}")
    if project_id:
        parts.append(f"project_id={project_id}")
    return f"/project-people?{'&'.join(parts)}"


def _schedule_todos(actor, *, counts_only, authorization=None, category=None):
    inbox = category == "inbox"
    read_scope = None
    if counts_only or inbox:
        # Other approval sources can be available to accounts with no scheduling access.
        actor = active_user(actor)
        if actor is None:
            return
        read_scope = business_permission_scope(actor, "annotation.read_personnel_schedule")
        if read_scope == "none":
            return
    else:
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
        inbox=inbox,
    )
    # Return is an action of the borrowing project. The deep link can still show a
    # task receipt when the operator's own project is excluded, without a return button.
    if category not in {"cases", "workspace"} and read_scope != "all_except_self":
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


def _arrangement_created_at(plan, source, created_at_by_request):
    req_item_id = source.get("request_item_id")
    if isinstance(req_item_id, int) and not isinstance(req_item_id, bool):
        created = created_at_by_request.get(req_item_id)
        if created is not None:
            return created
    for key in ("requested_at", "created_at", "confirmed_at", "decided_at"):
        raw = source.get(key)
        if isinstance(raw, str) and raw.strip():
            with suppress(ValueError):
                parsed = datetime.fromisoformat(raw.strip())
                return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=BUSINESS_ZONE)
    return day_start(plan.starts_on)


def _arrangement_todos(
    actor,
    person_id,
    *,
    counts_only,
    include_cases=True,
    include_plans=True,
    workspace=False,
    inbox=False,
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
    coord = not inbox and all(scopes.get(key) == "all" for key in COORDINATION_PERMISSIONS)
    projects = Project.objects.filter(operator_filter(person_id))
    backfill = Q(reason="UNCOVERED", using_pm_id__isnull=False, manager_id__isnull=False) & ~Q(
        manager_id=F("using_pm_id")
    )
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
    if (counts_only or inbox) and scopes.get(
        "annotation.read_personnel_schedule"
    ) == "all_except_self":
        # Former managers may read through historical proof under self access. With
        # all_except_self the current PM/PA project is excluded and the historical
        # self-read fallback also denies it (see _visible_output_cases).
        allowed_cases &= ~Q(project_id__in=projects)
    coordination = (
        ~backfill
        & ~Q(reason__in=NON_COVERAGE_CASE_REASONS, using_pm_id__isnull=False)
        & ~Q(reason__in=DATA_QUALITY_CASE_REASONS)
    )
    cases = cases.filter((coordination if coord else Q(pk__in=[])) | (backfill & allowed_cases))
    if inbox or counts_only:
        # Avoid loading/checking pending requests per observation when the case's
        # project and person have no candidate pending transfer or loan.
        pending = PersonnelArrangement.objects.filter(
            project_id=OuterRef("project_id"),
            person_id=OuterRef("person_id"),
            manager_id=OuterRef("using_pm_id"),
            kind__in=["TRANSFER", "SECONDMENT"],
            status="PENDING",
        )
        cases = cases.annotate(has_pending_request=Exists(pending))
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
            req_item_id
            for plan in plans
            for source in [source_dict(plan.source)]
            for req_item_id in [source.get("request_item_id")]
            if isinstance(req_item_id, int) and not isinstance(req_item_id, bool)
        }
        created_at_by_request = (
            dict(
                PersonnelScheduleItem.objects.filter(pk__in=request_item_ids).values_list(
                    "pk", "created_at"
                )
            )
            if request_item_ids
            else {}
        )
    for plan in plans:
        source = source_dict(plan.source)
        project_id = source.get("original_project_id")
        if not project_id or not source.get("original_pm_id"):
            continue
        try:
            if "historical_evidence" in source:
                verified_through = source.get("verified_through")
                end_day = plan.ends_on or (
                    date.fromisoformat(verified_through)
                    if isinstance(verified_through, str) and verified_through
                    else plan.starts_on
                )
                dates = (plan.starts_on, end_day)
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
            created_at=_arrangement_created_at(plan, source, created_at_by_request),
            historical="historical_evidence" in source,
            target_url=schedule_target(arrangement_id=plan.pk, project_id=project_id),
        )
    cases = list(cases.order_by("pk"))
    preload_clockin_rows(cases)
    backfills = [
        case
        for case in cases
        if case.reason == "UNCOVERED" and case.using_pm_id and case.manager_id
    ]
    prefetch_related_objects(
        backfills,
        Prefetch(
            "observations",
            queryset=PersonnelOutputObservation.objects.only("work_date"),
            to_attr="_recheck_observations",
        ),
    )
    historical_rights = {}

    def can_recheck(project_id, pm_id, day):
        key = (project_id, pm_id, day)
        if key not in historical_rights:
            try:
                _authorize_historical_project(actor, project_id, pm_id, "recheck", (day, day))
            except (PermissionDenied, SchedulingVerificationRequired):
                historical_rights[key] = False
            else:
                historical_rights[key] = True
        return historical_rights[key]

    seen_anomalies = set()
    for case in cases:
        if case.using_pm_id and case.manager_id and case.reason == "UNCOVERED":
            days = {obs.work_date for obs in case._recheck_observations}
            days.update(obs.work_date for obs in case._current_observations)
            if not all(can_recheck(case.project_id, case.using_pm_id, day) for day in days):
                continue
            kind, title = "PERSONNEL_BACKFILL", "实际用人待补办"
        elif coord:
            kind, title = "PERSONNEL_COORDINATE", "人员产出待核实"
        else:
            continue
        if kind == "PERSONNEL_BACKFILL" and (inbox or counts_only):
            if not has_unrequested_output(case):
                continue
            state = "OPEN"
        elif case.reason in NON_COVERAGE_CASE_REASONS:
            # Coordination follows the live person/day warning even before case links catch up.
            state = "OPEN" if current_anomaly_case_rows(case) else "CLOSED"
        else:
            state = output_case_state(case, pending=not (counts_only or workspace))
        if state != "CLOSED":
            if case.reason in NON_COVERAGE_CASE_REASONS and (counts_only or workspace):
                key = case_group_key(case.person_id, case.reason, case.pk)
                if key in seen_anomalies:
                    continue
                seen_anomalies.add(key)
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
                reason=case.reason,
                target_url=schedule_target(case_id=case.pk, project_id=case.project_id),
            )


def personnel_schedule_todos(actor, *, category=None):
    rows = list(_schedule_todos(actor, counts_only=False, category=category))
    if category is not None:
        return rows
    groups = {}
    result = []
    for row in rows:
        if row.get("reason") not in NON_COVERAGE_CASE_REASONS:
            result.append(row)
            continue
        key = case_group_key(row["person_id"], row["reason"], row["case_id"])
        if key not in groups:
            groups[key] = row
            result.append(row)
        else:
            group = groups[key]
            group.setdefault("project_ids", {group["project_id"]}).add(row["project_id"])
            group["target_url"] = f"/project-people?view=cases&row_key={key}"
    return result


def _format_period(starts_on, ends_on=None):
    if not starts_on:
        return ""
    if ends_on and ends_on != starts_on:
        return f"{starts_on.isoformat()} 至 {ends_on.isoformat()}"
    return starts_on.isoformat()


def _format_case_hours(observations):
    total = Decimal(0)
    count = 0
    for obs in observations:
        count += 1
        raw = obs.evidence.snapshot.get("attendance_hours") if obs.evidence else None
        if raw is not None:
            with suppress(InvalidOperation):
                total += Decimal(str(raw))
    if not count:
        return ""
    if total > 0:
        text = format(total.normalize(), "f")
        hours = text.rstrip("0").rstrip(".") if "." in text else text
        return f"{count} 条明细 · {hours} 小时"
    return f"{count} 条明细"


def scheduling_pending_inbox_items(actor):
    rows = personnel_schedule_todos(actor, category="inbox")
    projects = dict(
        Project.objects.filter(pk__in={row["project_id"] for row in rows}).values_list(
            "pk", "project_name"
        )
    )
    people = dict(
        Person.objects.filter(pk__in={row["person_id"] for row in rows}).values_list("pk", "name")
    )
    arrangement_ids = {row["arrangement_id"] for row in rows if row.get("arrangement_id")}
    arrangements = (
        PersonnelArrangement.objects.filter(pk__in=arrangement_ids)
        .only("pk", "starts_on", "ends_on", "kind")
        .in_bulk()
        if arrangement_ids
        else {}
    )
    case_ids = {row["case_id"] for row in rows if row.get("case_id")}
    cases = (
        {
            case.pk: case
            for case in current_case_observations(
                PersonnelOutputCase.objects.filter(pk__in=case_ids)
            )
        }
        if case_ids
        else {}
    )
    items = []
    for row in rows:
        period_summary = ""
        hours_summary = ""
        reason_label = ""
        if row.get("case_id") and row["case_id"] in cases:
            case = cases[row["case_id"]]
            period_summary = _format_period(case.starts_on, case.ends_on)
            hours_summary = _format_case_hours(case._current_observations)
            reason_label = "跨 PM 出勤缺少流程" if case.reason == "UNCOVERED" else case.reason
        elif row.get("arrangement_id") and row["arrangement_id"] in arrangements:
            plan = arrangements[row["arrangement_id"]]
            period_summary = _format_period(plan.starts_on, plan.ends_on)
            reason_label = "长期使用" if plan.kind == "TRANSFER" else "短期使用"
        items.append(
            {
                "key": f"{row['kind']}:{row.get('case_id') or row['arrangement_id']}",
                "kind": row["kind"],
                "title": row["title"],
                "project_id": row["project_id"],
                "project_name": projects[row["project_id"]],
                "person_name": people.get(row["person_id"], "身份待核实"),
                "target_url": row["target_url"],
                "created_at": row["created_at"],
                "period_summary": period_summary,
                "hours_summary": hours_summary,
                "reason_label": reason_label,
            }
        )
    return items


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
    projects = Project.objects.in_bulk(
        {pk for row in rows for pk in row.get("project_ids", [row["project_id"]])}
    )
    for row in rows:
        members = [projects[pk] for pk in sorted(row.get("project_ids", [row["project_id"]]))]
        project = projects[row["project_id"]]
        if search and search.casefold() not in row["title"].casefold():
            matches = [
                p
                for p in members
                if search.casefold() in f"{p.project_name} {p.project_code}".casefold()
            ]
            if not matches:
                continue
            project = matches[0]
        case_id = row.get("case_id")
        pk = case_id or row["arrangement_id"]
        # Negative display IDs keep the two live projections disjoint from persisted project work.
        yield dict(
            id=-(2 * pk + bool(case_id)),
            project_id=project.pk,
            project_code=project.project_code,
            project_name="、".join(p.project_name for p in members),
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
