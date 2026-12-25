"""Single project assessment, with immutable checkout and onboarding recovery."""

from datetime import datetime, time
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.models import Project
from modules.annotation.types import TERMINAL_PROJECT_STATUSES
from modules.audit.services import record_business_operation
from modules.iam import services as iam
from modules.organization import services as organization
from modules.organization.models import Organization
from modules.payroll import services as payroll

from ..models import (
    Candidate,
    CandidateTrainingWriteback,
    PendingOnboarding,
    Person,
    ProjectTrainingEnrollment,
    TrainingCheckout,
)
from .candidate_sample_supplement import lock_local_candidate_updates
from .candidate_training import _link_with_recovery, _reconcile_after_training
from .project_training_periods import (
    assessable_candidates,
    assessment_department_ids,
    assessment_project_ids,
    can_assess_candidate,
    can_assess_department,
    locked_department_schedule,
    locked_schedule,
    require_training_actor,
    training_workday_dates,
)
from .training_checkouts import BUSINESS_TZ


def project_subsidy_days(value, maximum):
    if value is None or isinstance(value, bool):
        raise HttpError(422, "项目淘汰时必须核定补贴天数，明确填写 0 有效")
    try:
        days = Decimal(str(value))
    except InvalidOperation:
        days = Decimal("NaN")
    if (
        not days.is_finite()
        or not 0 <= days <= maximum
        or days.normalize().as_tuple().exponent < -8
    ):
        raise HttpError(422, f"补贴天数须在 0 至本次锁定的 {maximum} 天之间，最多保留 8 位小数")
    return abs(days) if days == 0 else days


def _latest_writebacks(candidate_ids):
    if not candidate_ids:
        return {}
    latest_writebacks = {}
    for row in CandidateTrainingWriteback.objects.filter(candidate_id__in=candidate_ids).order_by(
        "candidate_id", "-revision"
    ):
        if row.candidate_id not in latest_writebacks:
            latest_writebacks[row.candidate_id] = row
    return latest_writebacks


def _candidate_lifecycle_status(candidate, enrollment, checkout):
    details = candidate.details if isinstance(candidate.details, dict) else {}
    training = details.get("local_training")
    day_one = training.get("day_1") if isinstance(training, dict) else None
    day_two = training.get("day_2") if isinstance(training, dict) else None
    first_day_status = details.get("first_day_status")
    if candidate.status != "ACTIVE" or details.get("training_terminated_at"):
        return "terminated"
    if enrollment is not None:
        return enrollment.state
    if checkout is not None and checkout.intention == "decline":
        return "pre_abandoned"
    if first_day_status == "岗前培训中放弃":
        return "pre_abandoned"
    if isinstance(first_day_status, str) and first_day_status.startswith("放弃到岗"):
        return "abandoned"
    if isinstance(day_two, dict):
        if day_two.get("outcome") == "eliminated":
            return "eliminated"
        if "passed_date" in day_two or day_two.get("outcome", "passed") == "passed":
            return "passed"
    if isinstance(day_one, dict):
        if day_one.get("outcome") == "eliminated":
            return "eliminated"
        if "passed_date" in day_one:
            return "passed"
    if first_day_status == "通过":
        return "passed"
    if first_day_status == "淘汰":
        return "eliminated"
    if first_day_status == "培训中":
        return "training"
    return "pending"


def _checkout_state(checkout):
    if checkout is None:
        return "not_checked_out"
    return "declined" if checkout.intention == "decline" else "matched"


def _onboarding_status(onboarding, *, link_issue=None):
    if onboarding is None:
        return "link_issue" if link_issue else None
    details = onboarding.details if isinstance(onboarding.details, dict) else {}
    exit_state = (details.get("exit") or {}).get("state") if isinstance(details, dict) else None
    if details.get("training_terminated_at") or exit_state == "terminated":
        return "terminated"
    if onboarding.status != "ACTIVE" or (
        onboarding.person_id and onboarding.person.employment_status == Person.EmploymentStatus.LEFT
    ):
        return "exited"
    if exit_state == "requires_approval":
        return "exit_pending"
    registration_completed = bool(onboarding.person_id or details.get("registration_completed"))
    if registration_completed:
        contract_status = details.get("contract_status")
        return "completed" if contract_status == "signed" else "pending_contract"
    return "in_progress"


def training_projections(actor, candidates):
    candidate_ids = [candidate.pk for candidate in candidates if candidate is not None]
    if not candidate_ids:
        return {}
    enrollments = list(ProjectTrainingEnrollment.objects.filter(candidate_id__in=candidate_ids))
    if not enrollments:
        return {}
    enrolled_ids = [enrollment.candidate_id for enrollment in enrollments]
    latest_writebacks = _latest_writebacks(enrolled_ids)
    from .project_training_periods import training_permission
    from .training_subsidy import can_view_amount

    show_money = can_view_amount(actor)
    review = training_permission(actor, "hr.review_training_checkout")
    projects = assessment_project_ids(actor)
    departments = assessment_department_ids(actor)
    assessable = assessable_candidates(
        actor,
        [
            (enrollment.project_id, enrollment.candidate_id)
            for enrollment in enrollments
            if enrollment.project_id is not None
        ],
        projects=projects,
    )
    now = timezone.now()
    schedule_cache = {}
    projections = {}
    for enrollment in enrollments:
        deadline = (
            datetime.combine(enrollment.deadline_on, time(18), tzinfo=BUSINESS_TZ)
            if enrollment.deadline_on
            else None
        )
        latest = latest_writebacks.get(enrollment.candidate_id)
        if enrollment.project_id is not None:
            may_assess = (enrollment.project_id, enrollment.candidate_id) in assessable
        else:
            may_assess = can_assess_department(
                actor, enrollment.department_id, departments=departments
            )
        schedule_key = (enrollment.company_id, enrollment.started_on, enrollment.locked_days)
        if schedule_key not in schedule_cache:
            schedule_cache[schedule_key] = training_workday_dates(*schedule_key)
        projections[enrollment.candidate_id] = {
            "id": enrollment.pk,
            "version": enrollment.version,
            "project_id": enrollment.project_id,
            "department_id": enrollment.department_id,
            "state": enrollment.state,
            "locked_days": enrollment.locked_days,
            "started_on": enrollment.started_on,
            "deadline_on": enrollment.deadline_on,
            "calendar_issue": enrollment.calendar_issue,
            "overdue": enrollment.state == "training" and deadline is not None and now > deadline,
            "assessed_at": enrollment.assessed_at,
            "assessed_day": enrollment.assessment.get("assessed_day"),
            "schedule_dates": schedule_cache[schedule_key],
            "can_assess": enrollment.state == "training" and may_assess,
            "subsidy_days": enrollment.assessment.get("subsidy_days") if show_money else None,
            "subsidy_amount": enrollment.assessment.get("subsidy_amount") if show_money else None,
            "writeback_state": latest.state if latest else None,
            "writeback_error": latest.error_code if latest else "",
            "can_retry_writeback": bool(
                latest and latest.state in {"blocked", "failed"} and (review or may_assess)
            ),
            "can_repair_schedule": bool(
                (review or (enrollment.department_id is not None and may_assess))
                and not enrollment.deadline_on
            ),
        }
    return projections


def training_projection(actor, candidate):
    return training_projections(actor, [candidate]).get(candidate.pk)


def project_training_detail(actor, candidate_id):
    from .onboarding_access import permits_onboarding_action
    from .project_training_periods import current_policy_days_map, training_permission

    allowed_projects = assessment_project_ids(actor)
    allowed_departments = assessment_department_ids(actor)
    candidate = (
        Candidate.objects.filter(pk=candidate_id)
        .exclude(formal_source__disposition="external")
        .first()
    )
    if candidate is None:
        raise PermissionDenied
    enrollment = ProjectTrainingEnrollment.objects.filter(candidate=candidate).first()
    target_project_id = (
        enrollment.project_id if enrollment is not None else candidate.training_project_id
    )
    target_department_id = (
        enrollment.department_id if enrollment is not None else candidate.training_department_id
    )
    if target_project_id:
        allowed = can_assess_candidate(
            actor, candidate.pk, target_project_id, projects=allowed_projects
        )
        configured_days = current_policy_days_map([target_project_id])[target_project_id]
        may_retry_owner = target_project_id in allowed_projects
    elif target_department_id:
        allowed = can_assess_department(
            actor, target_department_id, departments=allowed_departments
        )
        configured_days = 3
        may_retry_owner = target_department_id in allowed_departments
    else:
        allowed = False
        configured_days = None
        may_retry_owner = False
    if not allowed:
        raise PermissionDenied
    checkout = (
        TrainingCheckout.objects.filter(candidate=candidate, match_state="matched")
        .order_by("-submitted_at", "-pk")
        .first()
    )
    latest_writeback = _latest_writebacks([candidate.pk]).get(candidate.pk)
    projection = training_projection(actor, candidate)
    details = candidate.details if isinstance(candidate.details, dict) else {}
    local_training = details.get("local_training")
    result = local_training.get("day_2", {}) if isinstance(local_training, dict) else {}
    if not isinstance(result, dict):
        result = {}
    review = training_permission(actor, "hr.review_training_checkout")
    return {
        "id": candidate.pk,
        "name": details.get("name"),
        "first_day_status": details.get("first_day_status"),
        "candidate_status": _candidate_lifecycle_status(candidate, enrollment, checkout),
        "configured_training_days": configured_days,
        "project_training": projection,
        "writeback_state": latest_writeback.state if latest_writeback else None,
        "writeback_error": latest_writeback.error_code if latest_writeback else "",
        "can_retry_writeback": bool(
            latest_writeback
            and latest_writeback.state in {"blocked", "failed"}
            and (review or may_retry_owner)
        ),
        "onboarding_id": result.get("onboarding_id")
        if permits_onboarding_action(actor, "hr.view_pendingonboarding")
        else None,
        "onboarding_link_issue": result.get("onboarding_link_issue"),
        "can_retry_training_link": bool(
            result.get("onboarding_link_issue")
            and permits_onboarding_action(actor, "hr.add_pendingonboarding")
        ),
    }


def project_candidates(actor, project_id, *, q="", status="", page=1, page_size=20):
    from modules.annotation.services import member_project_ids, project_for_actor

    from .onboarding_access import permits_onboarding_action
    from .project_training_periods import current_policy_days_map, training_permission

    require_training_actor(actor)
    if not settings.HR_ONBOARDING_ENABLED:
        raise HttpError(404, "项目候选人功能尚未启用")
    if page < 1 or not 1 <= page_size <= 100:
        raise HttpError(422, "分页参数无效")
    project = project_for_actor(actor, project_id, include_members=True)
    person_id = iam.active_person_id(actor)
    is_project_manager = bool(
        person_id and person_id in {project.pm_id, project.deputy_pm_id, project.mentor_pm_id}
    )
    has_member_assess = project.pk in member_project_ids(actor, "training_assess")
    has_global_training = permits_onboarding_action(actor, "hr.manage_candidate_training_scope")
    if not (is_project_manager or has_member_assess or has_global_training):
        raise PermissionDenied

    qs = (
        Candidate.objects.filter(training_project_id=project.pk)
        .exclude(formal_source__disposition="external")
        .order_by("-pk")
    )
    term = (q or "").strip()
    if term:
        qs = qs.filter(
            Q(details__name__icontains=term) | Q(details__recruitment_number__icontains=term)
        )
    candidates = list(qs)
    candidate_ids = [candidate.pk for candidate in candidates]
    enrollments = (
        {
            row.candidate_id: row
            for row in ProjectTrainingEnrollment.objects.filter(candidate_id__in=candidate_ids)
        }
        if candidate_ids
        else {}
    )
    checkouts = {}
    if candidate_ids:
        for checkout in TrainingCheckout.objects.filter(
            candidate_id__in=candidate_ids, match_state="matched"
        ).order_by("candidate_id", "-submitted_at", "-pk"):
            checkouts.setdefault(checkout.candidate_id, checkout)

    classified = []
    counts = {
        "all": 0,
        "pending": 0,
        "training": 0,
        "passed": 0,
        "eliminated": 0,
        "abandoned": 0,
    }
    for candidate in candidates:
        enrollment = enrollments.get(candidate.pk)
        checkout = checkouts.get(candidate.pk)
        lifecycle = _candidate_lifecycle_status(candidate, enrollment, checkout)
        counts["all"] += 1
        if lifecycle in {"pending", "training", "passed", "eliminated"}:
            counts[lifecycle] += 1
        else:
            counts["abandoned"] += 1
        classified.append((candidate, enrollment, checkout, lifecycle))

    status_filter = (status or "").strip()
    if status_filter and status_filter != "all":
        if status_filter in {"pending", "not_arrived"}:
            filtered = [entry for entry in classified if entry[3] == "pending"]
        elif status_filter in {"training", "passed", "eliminated", "pre_abandoned", "terminated"}:
            filtered = [entry for entry in classified if entry[3] == status_filter]
        elif status_filter == "abandoned":
            filtered = [
                entry
                for entry in classified
                if entry[3] in {"pre_abandoned", "abandoned", "terminated"}
            ]
        else:
            filtered = classified
    else:
        filtered = classified

    total = len(filtered)
    start = (page - 1) * page_size
    page_entries = filtered[start : start + page_size]
    page_candidates = [entry[0] for entry in page_entries]
    page_ids = [candidate.pk for candidate in page_candidates]

    projections = training_projections(actor, page_candidates)
    writebacks = _latest_writebacks(page_ids)
    configured_days = current_policy_days_map([project.pk])[project.pk]
    allowed_assessment_projects = assessment_project_ids(actor)
    can_view_onboarding = permits_onboarding_action(actor, "hr.view_pendingonboarding")
    can_add_onboarding = permits_onboarding_action(actor, "hr.add_pendingonboarding")
    review_checkout = training_permission(actor, "hr.review_training_checkout")
    is_terminal = project.status in TERMINAL_PROJECT_STATUSES

    onboarding_ids = set()
    for candidate in page_candidates:
        details = candidate.details if isinstance(candidate.details, dict) else {}
        local_training = details.get("local_training")
        day_two = local_training.get("day_2") if isinstance(local_training, dict) else None
        onboarding_id = day_two.get("onboarding_id") if isinstance(day_two, dict) else None
        if type(onboarding_id) is int and onboarding_id > 0:
            onboarding_ids.add(onboarding_id)
    onboardings = (
        {
            row.pk: row
            for row in PendingOnboarding.objects.filter(pk__in=onboarding_ids).select_related(
                "person"
            )
        }
        if onboarding_ids
        else {}
    )

    items = []
    for candidate, enrollment, checkout, lifecycle in page_entries:
        details = candidate.details if isinstance(candidate.details, dict) else {}
        local_training = details.get("local_training")
        day_two = local_training.get("day_2") if isinstance(local_training, dict) else None
        if not isinstance(day_two, dict):
            day_two = {}
        raw_onboarding_id = day_two.get("onboarding_id")
        onboarding = onboardings.get(raw_onboarding_id) if type(raw_onboarding_id) is int else None
        onboarding_link_issue = day_two.get("onboarding_link_issue")
        projection = projections.get(candidate.pk)
        writeback = writebacks.get(candidate.pk)
        can_assess = bool(projection and projection["can_assess"])
        can_retry_writeback = bool(
            writeback
            and writeback.state in {"blocked", "failed"}
            and (review_checkout or (not is_terminal and project.pk in allowed_assessment_projects))
        )
        can_retry_link = bool(
            onboarding_link_issue
            and can_add_onboarding
            and project.pk in allowed_assessment_projects
        )
        assessed_outcome = (
            enrollment.state
            if enrollment is not None and enrollment.state in {"passed", "eliminated"}
            else (
                day_two.get("outcome")
                if day_two.get("outcome") in {"passed", "eliminated"}
                else ("passed" if "passed_date" in day_two else None)
            )
        )
        items.append(
            {
                "id": candidate.pk,
                "candidate_id": candidate.pk,
                "name": details.get("name"),
                "recruitment_number": details.get("recruitment_number"),
                "role": details.get("role"),
                "work_location": details.get("work_location"),
                "arrival_date": details.get("arrival_date"),
                "actual_arrival_date": (
                    checkout.business_date.isoformat() if checkout is not None else None
                ),
                "checkout_state": _checkout_state(checkout),
                "checkout_submitted_at": checkout.submitted_at if checkout is not None else None,
                "training_location": checkout.training_location if checkout is not None else None,
                "decline_reason": (
                    checkout.decline_reason
                    if checkout is not None and checkout.intention == "decline"
                    else None
                ),
                "candidate_status": lifecycle,
                "first_day_status": details.get("first_day_status"),
                "training_flow": details.get("training_flow") or "legacy",
                "configured_training_days": configured_days,
                "project_training": projection,
                "assessed_outcome": assessed_outcome,
                "assessed_at": enrollment.assessed_at if enrollment is not None else None,
                "writeback_state": writeback.state if writeback else None,
                "writeback_error": writeback.error_code if writeback else "",
                "onboarding_status": _onboarding_status(
                    onboarding, link_issue=onboarding_link_issue
                ),
                "onboarding_id": raw_onboarding_id if can_view_onboarding else None,
                "onboarding_link_issue": onboarding_link_issue,
                "can_assess": can_assess,
                "can_retry_writeback": can_retry_writeback,
                "can_update_status": not is_terminal
                and (can_assess or can_retry_writeback or can_retry_link),
            }
        )

    return {
        "project_id": project.pk,
        "project_status": project.status,
        "is_terminal": is_terminal,
        "total": total,
        "page": page,
        "page_size": page_size,
        "counts": counts,
        "items": items,
    }


def project_training_personnel_states(project_ids):
    enrollments = list(
        ProjectTrainingEnrollment.objects.filter(
            project_id__isnull=False, project_id__in=project_ids
        ).values_list(
            "project_id",
            "candidate_id",
            "state",
            "candidate__details__local_training__day_2__onboarding_id",
        )
    )
    onboarding_ids = {pk for _, _, _, pk in enrollments if type(pk) is int and pk > 0}
    active_links = {
        pk: str(candidate_id)
        for pk, candidate_id in PendingOnboarding.objects.filter(
            pk__in=onboarding_ids, status="ACTIVE"
        )
        .filter(
            Q(person_id__isnull=True)
            | (
                Q(person__status="ACTIVE")
                & ~Q(person__employment_status=Person.EmploymentStatus.LEFT)
            )
        )
        .values_list("pk", "details__local_training_candidate_id")
    }
    return {
        (project_id, candidate_id): {
            "state": state,
            "current_member": state in {"training", "passed"}
            and (onboarding_id is None or active_links.get(onboarding_id) == str(candidate_id)),
        }
        for project_id, candidate_id, state, onboarding_id in enrollments
    }


def assessable_project_training_candidates(actor, candidates):
    if not candidates:
        return set()
    try:
        allowed = assessment_project_ids(actor)
    except PermissionDenied:
        return set()
    return assessable_candidates(actor, candidates, projects=allowed)


def project_training_personnel(actor, project_id):
    states = project_training_personnel_states([project_id])
    assessable = assessable_project_training_candidates(
        actor,
        [
            key
            for key, value in states.items()
            if value["current_member"] and value["state"] == "training"
        ],
    )
    return {key[1]: {**value, "can_assess": key in assessable} for key, value in states.items()}


@transaction.atomic
def assess_project_training(
    actor, candidate_id, *, outcome, expected_version, subsidy_days=None, day=None
):
    if outcome not in {"passed", "eliminated"}:
        raise HttpError(422, "请选择通过或淘汰")
    allowed_projects = assessment_project_ids(actor)
    allowed_departments = assessment_department_ids(actor)
    lock_local_candidate_updates()
    candidate = Candidate.objects.select_for_update().filter(pk=candidate_id).first()
    enrollment = (
        ProjectTrainingEnrollment.objects.select_for_update().filter(candidate=candidate).first()
    )
    if enrollment is None:
        raise PermissionDenied
    if enrollment.project_id is not None:
        if not can_assess_candidate(
            actor, candidate_id, enrollment.project_id, projects=allowed_projects
        ):
            raise PermissionDenied
        Project.objects.select_for_update().get(pk=enrollment.project_id)
        if not can_assess_candidate(actor, candidate_id, enrollment.project_id):
            raise PermissionDenied
    else:
        if not can_assess_department(
            actor, enrollment.department_id, departments=allowed_departments
        ):
            raise PermissionDenied
        organization.lock_structure_mutation()
        department = (
            Organization.objects.select_for_update(of=("self",))
            .select_related("company")
            .filter(pk=enrollment.department_id)
            .first()
        )
        if (
            department is None
            or department.organization_type != "DEPARTMENT"
            or department.status != "ACTIVE"
            or department.deleted_at is not None
            or department.company is None
            or department.company.status != "ACTIVE"
            or department.company.deleted_at is not None
            or not can_assess_department(actor, department.pk)
        ):
            raise PermissionDenied
    if day is not None and (type(day) is not int or not 1 <= day <= enrollment.locked_days):
        raise HttpError(422, f"评定天数须在 1 至本次锁定的 {enrollment.locked_days} 天之间")
    if candidate.status != "ACTIVE" or candidate.details.get("training_terminated_at"):
        raise HttpError(409, "本次培训已退出，请核对现有办理记录")
    if enrollment.state != "training":
        if (
            enrollment.state == outcome
            and (day is None or enrollment.assessment.get("assessed_day") == day)
            and (
                outcome == "passed"
                or project_subsidy_days(subsidy_days, enrollment.locked_days)
                == Decimal(enrollment.assessment["subsidy_days"])
            )
        ):
            return training_projection(actor, candidate)
        raise HttpError(409, "已有最终培训结果，请刷新后核对")
    if enrollment.version != expected_version:
        raise HttpError(409, "培训记录已变化，请刷新后重试")
    now = timezone.now()
    result = {
        "flow": "project_v1",
        "outcome": outcome,
        "assessed_at": now.isoformat(),
        "assessed_day": day,
        "onboarding_id": None,
    }
    if outcome == "eliminated":
        max_subsidy_days = (
            enrollment.locked_days if day is None else min(day, enrollment.locked_days)
        )
        days = project_subsidy_days(subsidy_days, max_subsidy_days)
        result.update(
            subsidy_days=format(days, "f"),
            subsidy_amount=format(days * 80, "f"),
            locked_days=enrollment.locked_days,
        )
        try:
            with transaction.atomic():
                applied = payroll.record_training_subsidy(
                    candidate.pk,
                    basis="project_elimination",
                    days=days,
                    maximum=max_subsidy_days,
                    actor_id=actor.pk,
                )
        except DatabaseError:
            result["subsidy_generation"] = "failed"
        else:
            if not applied:
                result["subsidy_generation"] = "downstream_locked"
    else:
        result.update(
            passed_at=now.isoformat(), passed_date=now.astimezone(BUSINESS_TZ).date().isoformat()
        )
        result = _link_with_recovery(candidate, result)
        if result.get("onboarding_id") and not _reconcile_after_training(candidate):
            result["onboarding_link_issue"] = "onboarding_conflict"
    # day_2 is a compatibility projection for existing onboarding callers. It
    # contains the single final result and never fabricates a first-day pass.
    candidate.details = {
        **candidate.details,
        "first_day_status": "通过" if outcome == "passed" else "淘汰",
        "training_result": "通过" if outcome == "passed" else "淘汰",
        "local_training": {
            **candidate.details.get("local_training", {}),
            "flow": "project_v1",
            "day_2": result,
        },
    }
    candidate.save(update_fields=["details", "updated_at"])
    enrollment.state = outcome
    enrollment.assessment = result
    enrollment.assessed_by = actor
    enrollment.assessed_at = now
    enrollment.version += 1
    enrollment.save()
    from .onboarding_handoffs import resolve_training_handoffs
    from .training_effects import queue_training_writeback
    from .training_reminders import reconcile_training_reminder

    values = {
        "first_day_status": candidate.details["first_day_status"],
        "training_result": candidate.details["training_result"],
    }
    if outcome == "eliminated":
        values["source_subsidy_days"] = result["subsidy_days"]
    queue_training_writeback(candidate, values)
    resolve_training_handoffs(actor, candidate.pk)
    if enrollment.project_id is not None:
        reconcile_training_reminder(enrollment.project_id, enrollment.deadline_on, actor=actor)
    record_business_operation(
        actor=actor,
        action="project_training.assessed",
        object_type="project_training",
        object_id=enrollment.pk,
        before={"state": "training", "version": expected_version},
        after={
            "state": outcome,
            "version": enrollment.version,
            "candidate_id": candidate.pk,
            "project_id": enrollment.project_id,
            "department_id": enrollment.department_id,
            "assessed_day": day,
            "onboarding_id": result.get("onboarding_id"),
            "subsidy_days": result.get("subsidy_days"),
            "subsidy_amount": result.get("subsidy_amount"),
        },
    )
    return training_projection(actor, candidate)


@transaction.atomic
def repair_training_schedule(actor, candidate_id):
    from .project_training_periods import training_permission

    require_training_actor(actor)
    has_review = training_permission(actor, "hr.review_training_checkout")
    allowed_departments = set() if has_review else assessment_department_ids(actor)
    if not has_review and not allowed_departments:
        raise PermissionDenied
    lock_local_candidate_updates()
    candidate = (
        Candidate.objects.select_for_update(of=("self",))
        .filter(pk=candidate_id)
        .exclude(formal_source__disposition="external")
        .first()
    )
    if candidate is None:
        raise PermissionDenied
    enrollment = (
        ProjectTrainingEnrollment.objects.select_for_update(of=("self",))
        .select_related("department")
        .filter(candidate=candidate)
        .first()
    )
    if enrollment is None:
        if not has_review:
            raise PermissionDenied
        raise HttpError(409, "该候选人尚未进入项目培训")
    if not has_review:
        if enrollment.department_id is None or not can_assess_department(
            actor, enrollment.department_id, departments=allowed_departments
        ):
            raise PermissionDenied
        organization.lock_structure_mutation()
        if not can_assess_department(actor, enrollment.department_id):
            raise PermissionDenied
    if enrollment.deadline_on:
        return training_projection(actor, candidate)
    if enrollment.project_id is not None:
        schedule = locked_schedule(enrollment.project_id, enrollment.checkout.submitted_at)
    else:
        schedule = locked_department_schedule(
            enrollment.department, enrollment.checkout.submitted_at
        )
    for key, value in schedule.items():
        setattr(enrollment, key, value)
    enrollment.version += 1
    enrollment.save()
    record_business_operation(
        actor=actor,
        action="project_training.schedule_repaired",
        object_type="project_training",
        object_id=enrollment.pk,
        after={
            "candidate_id": candidate.pk,
            "project_id": enrollment.project_id,
            "department_id": enrollment.department_id,
            "version": enrollment.version,
            "state": enrollment.calendar_issue or "ready",
        },
    )
    return training_projection(actor, candidate)


@transaction.atomic
def retry_training_writeback(actor, candidate_id):
    from .project_training_periods import training_permission
    from .training_effects import _enqueue

    require_training_actor(actor)
    lock_local_candidate_updates()
    candidate = (
        Candidate.objects.select_for_update(of=("self",))
        .filter(pk=candidate_id)
        .exclude(formal_source__disposition="external")
        .first()
    )
    if candidate is None:
        raise PermissionDenied
    enrollment = ProjectTrainingEnrollment.objects.filter(candidate=candidate).first()
    target_project_id = (
        enrollment.project_id if enrollment is not None else candidate.training_project_id
    )
    target_department_id = (
        enrollment.department_id if enrollment is not None else candidate.training_department_id
    )
    if not (
        (target_project_id and can_assess_candidate(actor, candidate_id, target_project_id))
        or (target_department_id and can_assess_department(actor, target_department_id))
        or training_permission(actor, "hr.review_training_checkout")
    ):
        raise PermissionDenied
    row = candidate.training_writebacks.select_for_update().order_by("-revision").first()
    if row and row.state in {"blocked", "failed"}:
        row.state = "pending"
        row.attempt_count = 0
        row.next_attempt_at = None
        row.error_code = ""
        row.save()
        _enqueue(row.pk)
        record_business_operation(
            actor=actor,
            action="project_training.writeback_retried",
            object_type="candidate_training_writeback",
            object_id=row.pk,
            after={"candidate_id": candidate_id, "version": row.revision, "state": "pending"},
        )
    return training_projection(actor, candidate)
