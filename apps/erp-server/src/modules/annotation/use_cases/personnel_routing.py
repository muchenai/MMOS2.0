"""Resolve today's confirmation side without altering the request-time evidence."""

from django.core.exceptions import PermissionDenied
from django.db.models import (
    BigIntegerField,
    Case,
    Count,
    Exists,
    F,
    Func,
    JSONField,
    OuterRef,
    Q,
    Subquery,
    When,
)

from ..models import (
    PersonnelArrangement,
    PersonnelManagementPeriod,
    PersonnelScheduleEvent,
    PersonnelScheduleEvidence,
)
from .personnel_scheduling import SchedulingConflict, SchedulingVerificationRequired
from .personnel_scheduling_access import personnel_schedule_project
from .personnel_scheduling_state import (
    active_memberships_on,
    covering_day,
    lock_schedule_projects,
    schedule_today,
)


def handling_project(plan):
    return plan.source.get("handling_project_id", plan.source.get("original_project_id"))


def handling_pm(plan):
    return plan.source.get("handling_pm_id", plan.source.get("original_pm_id"))


def _approval_source(plan):
    keys = ("handling_management_period_id", "handling_management_version")
    if all(type(plan.source.get(key)) is int for key in keys):
        return plan.source
    # Legacy evidence IDs alone identify neither the management period nor its revision.
    # Use only the original successful decision and its independently retained item result.
    action = "transfer" if plan.kind == "TRANSFER" else "loan"
    actor_id = plan.source.get("decision_actor_id", plan.actor_id)
    events = list(
        PersonnelScheduleEvent.objects.select_related("item").filter(
            action=f"{action}_confirmed",
            actor_id=actor_id,
            represented_pm_id=handling_pm(plan),
            item__person_id=plan.person_id,
            item__status="SUCCEEDED",
            item__request__actor_id=actor_id,
            item__request__action__in=[f"{action}_request", f"{action}_decide"],
            item__result__arrangement_id=plan.pk,
            item__result__status="CONFIRMED",
            payload__arrangement_id=plan.pk,
            payload__status="CONFIRMED",
        )[:2]
    )
    if len(events) == 1:
        event = events[0]
        saved = event.payload
        if (
            all(type(saved.get(key)) is int for key in keys)
            and all(saved[key] == event.item.result.get(key) for key in keys)
            and all(key not in plan.source or plan.source[key] == saved[key] for key in keys)
            and saved.get("handling_project_id", saved.get("original_project_id"))
            == handling_project(plan)
            and saved.get("handling_pm_id", saved.get("original_pm_id")) == handling_pm(plan)
            and saved.get("handling_work_id") == event.item.result.get("handling_work_id")
            and (
                "handling_work_id" not in plan.source
                or plan.source["handling_work_id"] == saved.get("handling_work_id")
            )
        ):
            return saved
    raise SchedulingVerificationRequired("APPROVAL_PERIOD_UNVERIFIED", current_version=plan.version)


def validate_approved_route(plan, period, day):
    source = _approval_source(plan)
    if (
        period.manager_id != handling_pm(plan)
        or period.pk != source["handling_management_period_id"]
        or period.version != source["handling_management_version"]
    ):
        raise SchedulingConflict("OWNERSHIP_CHANGED", current_version=plan.version)
    work_id = source.get("handling_work_id")
    if (
        work_id is None
        and active_memberships_on(plan.person_id, day)
        .filter(project_id=handling_project(plan))
        .exists()
    ):
        return
    work = verified_work_on(day).filter(
        person_id=plan.person_id, project_id=handling_project(plan), manager_id=period.manager_id
    )
    if work_id is not None:
        work = work.filter(pk=work_id)
    if not work.exists():
        raise SchedulingVerificationRequired(
            "HANDLING_PROJECT_UNVERIFIED", current_version=plan.version
        )


def _json_number(field):
    # Compare JSON numbers without casting untrusted source strings to integer.
    return Func(F(field), function="to_jsonb", output_field=JSONField())


def verified_work_on(day):
    proofs = PersonnelScheduleEvidence.objects.filter(verified=True).annotate(
        json_id=_json_number("pk")
    )
    return covering_day(
        PersonnelArrangement.objects.filter(
            kind="WORK",
            status__in=["ACTIVE", "ENDED"],
            manager_id=F("project__pm_id"),
            source__evidence_id__in=proofs.values("json_id"),
        ),
        day,
    )


def with_live_routes(plans):
    """One relational route for the inbox, badge and the locked decision."""
    day = schedule_today()
    person = OuterRef("person_id")
    periods = covering_day(
        PersonnelManagementPeriod.objects.filter(person_id=person, superseded_at__isnull=True), day
    )
    verified_period = periods.filter(evidence__verified=True)
    plans = plans.annotate(
        handling_management_period_id=Subquery(verified_period.values("pk")[:1]),
        handling_management_version=Subquery(verified_period.values("version")[:1]),
        handling_pm_id=Subquery(verified_period.values("manager_id")[:1]),
    )
    # Missing, unverified and overlapping management evidence all require review.
    invalid_period = Q(handling_pm_id__isnull=True) | Q(Exists(periods[1:]))
    same_pm = Q(source__original_pm_id=_json_number("handling_pm_id"))
    member = (
        active_memberships_on(person, day)
        .alias(json_project=_json_number("project_id"))
        .filter(
            json_project=OuterRef("source__original_project_id"),
            project__pm_id=OuterRef("handling_pm_id"),
        )
    )
    work = verified_work_on(day).filter(person_id=person, manager_id=OuterRef("handling_pm_id"))
    original_work = (
        work.alias(json_project=_json_number("project_id"))
        .filter(json_project=OuterRef("source__original_project_id"))
        .order_by("-pk")
    )
    unique_project = (
        work.values("person_id").annotate(n=Count("project_id", distinct=True)).filter(n=1)
    )
    work = work.order_by("-pk")
    from_member = same_pm & Exists(member)
    from_original_work = same_pm & Exists(original_work)
    return plans.annotate(
        handling_project_id=Case(
            When(invalid_period, then=None),
            When(from_member, then=Subquery(member.values("project_id")[:1])),
            When(from_original_work, then=Subquery(original_work.values("project_id")[:1])),
            When(Exists(unique_project), then=Subquery(work.values("project_id")[:1])),
            output_field=BigIntegerField(),
        ),
        handling_work_id=Case(
            When(invalid_period | from_member, then=None),
            When(from_original_work, then=Subquery(original_work.values("pk")[:1])),
            When(Exists(unique_project), then=Subquery(work.values("pk")[:1])),
            output_field=BigIntegerField(),
        ),
    )


def live_route(plan):
    row = (
        with_live_routes(PersonnelArrangement.objects.filter(pk=plan.pk))
        .values(
            "handling_project_id",
            "handling_pm_id",
            "handling_management_period_id",
            "handling_management_version",
            "handling_work_id",
        )
        .get()
    )
    if row["handling_project_id"] is None:
        code = "HANDLING_PROJECT_UNVERIFIED" if row["handling_pm_id"] else "MANAGEMENT_UNVERIFIED"
        raise SchedulingVerificationRequired(code, current_version=plan.version)
    return row


def authorize_live_decision(actor, row, kind, *, lock=False):
    personnel_schedule_project(
        actor, row.get("project_id"), row.get("represented_pm_id"), "confirm"
    )
    plan = PersonnelArrangement.objects.filter(
        pk=row.get("arrangement_id"),
        person_id=row["person_id"],
        kind=kind,
        source__historical_evidence__isnull=True,
    ).first()
    if plan is None:
        raise PermissionDenied
    if lock:
        lock_schedule_projects(
            plan.project_id, row["project_id"], plan.source.get("original_project_id")
        )
        personnel_schedule_project(
            actor, row["project_id"], row.get("represented_pm_id"), "confirm"
        )
    if plan.status != "PENDING":
        # 并发取消或已被处理时，原审批侧仍应收到 VERSION_CONFLICT / INVALID_STATE，
        # 而不是误报 FORBIDDEN；无权项目仍由上方权限与归属校验阻断。
        allowed_routes = {
            (plan.source.get("original_project_id"), plan.source.get("original_pm_id")),
            (plan.source.get("handling_project_id"), plan.source.get("handling_pm_id")),
        }
        if (row["project_id"], row["represented_pm_id"]) in allowed_routes:
            return
        raise PermissionDenied
    # Never disclose missing evidence to the operator of an unrelated project.
    try:
        route = live_route(plan)
    except SchedulingVerificationRequired:
        if row["project_id"] != plan.source.get("original_project_id"):
            raise PermissionDenied from None
        raise
    if (route["handling_project_id"], route["handling_pm_id"]) != (
        row["project_id"],
        row["represented_pm_id"],
    ):
        raise PermissionDenied
    return route
