"""Page and detail queries for authorized candidates, including unregistered people."""

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db.models import OuterRef, Q, Subquery
from ninja.errors import HttpError

from modules.integration.services import active_candidate_number_scope_digest
from modules.organization import services as organization_services
from modules.organization.models import Organization

from ..models import OnboardingMaterialIntake
from .candidate_training import (
    CORRECT_TRAINING,
    _eligible_for_training,
    _is_formal,
    _local_candidates,
    _training_schedule,
    _training_scope,
    _within_training_scope,
    recruitment_number_verified,
)
from .formal_candidate_intake import (
    TRAINING_SCOPE_UNVERIFIED,
    formal_training_scope_confirmed,
    training_scope_review_version,
)
from .onboarding_access import (
    authorize_onboarding_action,
    permits_material_review,
    permits_offer_material_issuance,
    permits_onboarding_action,
)
from .training_subsidy import subsidy_projections

QUERY_FIELDS = ("role", "work_location", "project", "recruiter")
DAY_ONE = "local_training__day_1"
DAY_TWO = "local_training__day_2"


def _candidate_query(actor):
    if not settings.HR_ONBOARDING_ENABLED:
        raise HttpError(404, "正式候选人库尚未启用")
    authorize_onboarding_action(actor, "hr.view_candidate")
    scope = _training_scope(actor)
    rows = _local_candidates(include_samples=False).select_related(
        "training_project", "training_department", "formal_source"
    )
    if scope is not None:
        person_id, department_cache = scope
        departments = Organization.objects.filter(
            manager_user_id=actor.pk, organization_type="DEPARTMENT", deleted_at__isnull=True
        ).values_list("pk", flat=True)
        department_cache.update(
            {pk: organization_services.is_department_manager(actor, pk) for pk in departments}
        )
        visible = Q(
            training_department_id__in=[pk for pk, allowed in department_cache.items() if allowed]
        )
        if person_id is not None:
            visible |= Q(training_project__pm_id=person_id)
        rows = rows.filter(visible)
    elif permits_material_review(actor):
        submitted = OnboardingMaterialIntake.objects.filter(
            Q(receipt__candidate_id=OuterRef("pk")) | Q(candidate_id=OuterRef("pk")),
            submitted_at__isnull=False,
        ).order_by("-pk")
        rows = rows.annotate(material_intake_id=Subquery(submitted.values("pk")[:1]))
    return rows, scope


def _row(actor, candidate, scope, *, number_scope_digest, subsidy=None):
    money = subsidy["money"] if subsidy else None
    details = candidate.details
    formal = _is_formal(candidate)
    source = candidate.formal_source if formal else None
    training = details.get("local_training", {})
    first, second = training.get("day_1", {}), training.get("day_2", {})
    latest = second or first
    first_outcome = first.get("outcome", "passed") if first else None
    first_label = {"passed": "通过", "eliminated": "淘汰"}.get(first_outcome)
    second_outcome = second.get("outcome", "passed") if second else None
    can_assess = (
        permits_onboarding_action(actor, "hr.change_candidate")
        and _eligible_for_training(candidate)
        and _within_training_scope(actor, candidate, scope, write=True)
    )
    can_open_case = permits_onboarding_action(actor, "hr.view_pendingonboarding")
    can_create = permits_onboarding_action(actor, "hr.add_pendingonboarding")
    can_verify = scope is None and can_assess and not formal
    number_verified = recruitment_number_verified(candidate, scope_digest=number_scope_digest)
    source_issues = list(source.issues) if source else []
    if source:
        if (
            source.disposition == "internal"
            and TRAINING_SCOPE_UNVERIFIED not in source_issues
            and not formal_training_scope_confirmed(candidate)
        ):
            source_issues.append(TRAINING_SCOPE_UNVERIFIED)
        if source.read_issue:
            source_issues.append(source.read_issue)
    return {
        "id": candidate.pk,
        "formal": formal,
        "source_record_id": source.record_id if source else candidate.source_key,
        "name": details.get("name"),
        "employee_no": details.get("employee_no"),
        "role": details.get("role"),
        "work_location": details.get("work_location"),
        "project": details.get("project"),
        "recruiter": details.get("recruiter"),
        "department": details.get("department"),
        "arrival_date": details.get("arrival_date"),
        "first_day_status": first_label or details.get("first_day_status"),
        "recruitment_number": details.get("recruitment_number"),
        "number_verified": number_verified,
        "training_schedule": training.get("schedule"),
        "last_assessed_at": latest.get("assessed_at") or latest.get("passed_at"),
        "training_passed_date": second.get("passed_date"),
        "day_one_passed": first_outcome == "passed",
        "day_one_outcome": first_outcome,
        "day_two_outcome": second_outcome,
        "subsidy_days": money["days"] if money else None,
        "subsidy_amount": money["amount"] if money else None,
        "training_subsidy": {**subsidy, "can_retry": subsidy["can_retry"] and can_assess}
        if subsidy
        else None,
        "reserve_requirement": latest.get("reserve_requirement"),
        "onboarding_id": second.get("onboarding_id") if can_open_case else None,
        "onboarding_link_issue": second.get("onboarding_link_issue"),
        "can_edit": can_assess,
        "can_create_onboarding": can_assess and (formal or can_create),
        "can_correct": bool(latest)
        and scope is None
        and can_assess
        and permits_onboarding_action(actor, CORRECT_TRAINING),
        "can_verify_number": can_verify,
        "can_assign_scope": scope is None and (formal or can_assess),
        "can_issue_material_link": scope is None
        and number_verified
        and can_assess
        and (not formal or permits_offer_material_issuance(actor)),
        "can_retry_training_link": formal
        and can_create
        and second_outcome == "passed"
        and bool(second.get("onboarding_link_issue"))
        and _within_training_scope(actor, candidate, scope, write=True),
        "has_onboarding": bool(second.get("onboarding_id")),
        "material_intake_id": getattr(candidate, "material_intake_id", None),
        "training_project_id": candidate.training_project_id,
        "training_department_id": candidate.training_department_id,
        "source_issues": source_issues,
        "last_source_read_at": source.last_success_at if source else None,
    }


def candidate_page(actor, *, query):
    rows, scope = _candidate_query(actor)
    if query.q:
        rows = rows.filter(
            Q(details__name__icontains=query.q)
            | Q(details__employee_no__icontains=query.q)
            | Q(details__recruitment_number__icontains=query.q)
        )
    for field in QUERY_FIELDS:
        value = getattr(query, field)
        if value:
            rows = rows.filter(**{f"details__{field}": value})
    if query.first_day:
        first_missing = Q(**{f"details__{DAY_ONE}__isnull": True})
        outcomes = {
            "training": first_missing & Q(details__first_day_status="培训中"),
            "pending": first_missing & ~Q(details__first_day_status="培训中"),
            "passed": Q(**{f"details__{DAY_ONE}__has_key": "passed_date"}),
            "eliminated": Q(**{f"details__{DAY_ONE}__outcome": "eliminated"}),
        }
        if query.first_day == "pending":
            outcomes["pending"] |= first_missing & Q(details__first_day_status__isnull=True)
        rows = rows.filter(outcomes[query.first_day])
    if query.result:
        if query.result == "pending":
            rows = rows.filter(**{f"details__{DAY_TWO}__isnull": True})
        elif query.result == "passed":
            rows = rows.filter(**{f"details__{DAY_TWO}__has_key": "passed_date"})
        else:
            rows = rows.filter(**{f"details__{DAY_TWO}__outcome": query.result})
    number_scope_digest = active_candidate_number_scope_digest()
    page = list(
        rows.order_by("-pk")[(query.page - 1) * query.page_size : query.page * query.page_size]
    )
    subsidies = subsidy_projections(actor, {candidate.pk: candidate.details for candidate in page})
    return {
        "total": rows.count(),
        "page": query.page,
        "page_size": query.page_size,
        "items": [
            _row(
                actor,
                candidate,
                scope,
                number_scope_digest=number_scope_digest,
                subsidy=subsidies.get(candidate.pk),
            )
            for candidate in page
        ],
    }


def candidate_detail(actor, candidate_id):
    rows, scope = _candidate_query(actor)
    candidate = rows.filter(pk=candidate_id).first()
    if candidate is None:
        if scope is not None:
            raise PermissionDenied
        raise HttpError(404, "未找到候选人")
    subsidies = subsidy_projections(actor, {candidate.pk: candidate.details})
    row = _row(
        actor,
        candidate,
        scope,
        number_scope_digest=active_candidate_number_scope_digest(),
        subsidy=subsidies.get(candidate.pk),
    )
    # The source projection stores no résumés, identity documents or attachment URLs.
    source = candidate.formal_source if row["formal"] else None
    return {
        **row,
        "training_schedule": _training_schedule(
            candidate.details, candidate.details.get("local_training", {}).get("schedule")
        ),
        "source": source.snapshot if source else None,
        "mapping_version": source.mapping_version if source else None,
        "number_verified_at": source.number_verified_at if source else None,
        "training_scope_version": (
            training_scope_review_version(candidate) if source and row["can_assign_scope"] else None
        ),
    }
