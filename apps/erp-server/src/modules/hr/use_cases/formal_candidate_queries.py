"""Page and detail queries for authorized candidates, including unregistered people."""

import re

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.db.models.fields.json import KeyTextTransform
from ninja.errors import HttpError

from modules.iam import services as iam
from modules.integration import services as integration_services
from modules.organization import services as organization_services
from modules.organization.models import Organization

from ..candidate_fields import canonical_snapshot
from ..models import CandidateSourceRecord, OnboardingMaterialIntake, TrainingCheckout
from .candidate_profile import (
    candidate_salary_person_id,
    detail_groups,
    onboarding_summary,
    salary_source_matches,
    visible_snapshot,
)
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
        from modules.annotation.services import member_project_ids

        person_id, department_cache = scope
        departments = list(
            Organization.objects.filter(
                manager_user_id=actor.pk, organization_type="DEPARTMENT", deleted_at__isnull=True
            ).values_list("pk", flat=True)
        )
        # 组织表只加载一次：原来每个候选部门都要在 is_department_manager 里全表重读。
        loaded = {row.pk: row for row in Organization.objects.all()} if departments else {}
        organization_context = {"departments": loaded}
        department_cache.update(
            {
                pk: organization_services.is_department_manager(
                    actor, pk, context=organization_context
                )
                for pk in departments
            }
        )
        visible = Q(
            training_department_id__in=[pk for pk, allowed in department_cache.items() if allowed]
        )
        visible |= Q(training_project_id__in=member_project_ids(actor, "training_assess"))
        if person_id is not None:
            visible |= (
                Q(training_project__pm_id=person_id)
                | Q(training_project__deputy_pm_id=person_id)
                | Q(training_project__mentor_pm_id=person_id)
            )
        rows = rows.filter(visible)
    return rows, scope


def _material_intake_ids(candidate_ids):
    ids = {cid for cid in candidate_ids if cid}
    if not ids:
        return {}
    intakes = (
        OnboardingMaterialIntake.objects.filter(
            Q(receipt__candidate_id__in=ids) | Q(candidate_id__in=ids),
            submitted_at__isnull=False,
        )
        .order_by("-pk")
        .values_list("pk", "candidate_id", "receipt__candidate_id")
    )
    result = {}
    for intake_id, candidate_id, receipt_candidate_id in intakes:
        for cid in (candidate_id, receipt_candidate_id):
            if cid in ids and cid not in result:
                result[cid] = intake_id
    return result


def _actor_permissions(actor):
    return {
        "change_candidate": permits_onboarding_action(actor, "hr.change_candidate"),
        "view_pendingonboarding": permits_onboarding_action(actor, "hr.view_pendingonboarding"),
        "add_pendingonboarding": permits_onboarding_action(actor, "hr.add_pendingonboarding"),
        "correct_training": permits_onboarding_action(actor, CORRECT_TRAINING),
        "issue_material_link": permits_offer_material_issuance(actor),
        "material_review": permits_material_review(actor),
    }


def _row(
    actor,
    candidate,
    scope,
    *,
    number_scope_digest,
    subsidy=None,
    configured_training_days=None,
    actor_perms=None,
    project_training=None,
    project_training_loaded=False,
    member_projects=None,
    material_intake_id=None,
    material_intake_loaded=False,
):
    perms = actor_perms if actor_perms is not None else _actor_permissions(actor)
    money = subsidy["money"] if subsidy else None
    details = candidate.details
    has_matched_checkout = (
        candidate.has_matched_checkout
        if hasattr(candidate, "has_matched_checkout")
        else candidate.training_checkouts.filter(match_state="matched").exists()
    )
    formal = _is_formal(candidate)
    source = candidate.formal_source if formal else None
    source_result = canonical_snapshot(source.snapshot).get("training_result") if source else None
    if (
        source_result is not None
        and not isinstance(source_result, str)
        and iam.business_permissions_enabled()
    ):
        source_result = None
    training = details.get("local_training", {})
    first, second = training.get("day_1", {}), training.get("day_2", {})
    third = training.get("day_3", {})
    own_second = (training.get("day_2_own") or {}) if "day_2_own" in training else second
    latest = second or first
    first_outcome = first.get("outcome", "passed") if first else None
    first_label = {"passed": "通过", "eliminated": "淘汰"}.get(first_outcome)
    second_outcome = second.get("outcome", "passed") if second else None
    third_outcome = third.get("outcome", "passed") if third else None
    within_write_scope = None

    def _can_write_scope():
        nonlocal within_write_scope
        if within_write_scope is None:
            within_write_scope = _within_training_scope(
                actor, candidate, scope, write=True, member_projects=member_projects
            )
        return within_write_scope

    can_manage_candidate = (
        perms["change_candidate"] and _eligible_for_training(candidate) and _can_write_scope()
    )
    can_assess = can_manage_candidate
    can_open_case = perms["view_pendingonboarding"]
    can_create = perms["add_pendingonboarding"]
    can_verify = scope is None and can_manage_candidate and not formal
    number_verified = recruitment_number_verified(candidate, scope_digest=number_scope_digest)
    source_issues = list(source.issues) if source else []
    if not project_training_loaded:
        from .project_training import training_projection

        project_training = (
            training_projection(actor, candidate)
            if details.get("training_flow") == "project_v1"
            else None
        )
    if details.get("training_flow") == "project_v1":
        can_assess = bool(project_training and project_training["can_assess"])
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
        "training_flow": details.get("training_flow", "legacy"),
        "configured_training_days": configured_training_days,
        "source_training_result": source_result,
        "project_training": project_training,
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
        "day_two_own_outcome": own_second.get("outcome", "passed") if own_second else None,
        "day_three_outcome": third_outcome,
        "training_result": {
            "passed": "通过",
            "eliminated": "淘汰",
            "reserve": "培训储备（历史）",
        }.get(second_outcome or ("eliminated" if first_outcome == "eliminated" else None)),
        "subsidy_days": money["days"] if money else None,
        "subsidy_amount": money["amount"] if money else None,
        "training_subsidy": {
            **subsidy,
            "can_retry": subsidy["can_retry"] and can_manage_candidate,
        }
        if subsidy
        else None,
        "reserve_requirement": latest.get("reserve_requirement"),
        "onboarding_id": second.get("onboarding_id") if can_open_case else None,
        "onboarding_link_issue": second.get("onboarding_link_issue"),
        "can_edit": can_assess,
        "can_create_onboarding": can_assess and (formal or can_create),
        "can_eliminate_first_day": not settings.HR_ONBOARDING_ENABLED,
        "can_correct": details.get("training_flow") != "project_v1"
        and bool(latest)
        and scope is None
        and can_assess
        and perms["correct_training"],
        "can_verify_number": can_verify,
        "can_assign_scope": scope is None and (formal or can_assess) and not has_matched_checkout,
        "can_issue_material_link": scope is None
        and number_verified
        and can_manage_candidate
        and (not formal or perms["issue_material_link"]),
        "can_retry_training_link": formal
        and can_create
        and second_outcome == "passed"
        and bool(second.get("onboarding_link_issue"))
        and _can_write_scope(),
        "has_onboarding": bool(second.get("onboarding_id")),
        "material_intake_id": (
            material_intake_id
            if material_intake_loaded
            else getattr(candidate, "material_intake_id", None)
        ),
        "training_project_id": candidate.training_project_id,
        "training_project_name": (
            candidate.training_project.project_name if candidate.training_project else None
        ),
        "training_department_id": candidate.training_department_id,
        "training_department_name": (
            candidate.training_department.organization_name
            if candidate.training_department
            else None
        ),
        "source_issues": source_issues,
        "last_source_read_at": source.last_success_at if source else None,
    }


def candidate_page(actor, *, query):
    rows, scope = _candidate_query(actor)
    if query.arrival_from and query.arrival_to and query.arrival_from > query.arrival_to:
        raise HttpError(422, "到岗日期起点不能晚于终点")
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
    if query.arrival_from or query.arrival_to:
        rows = rows.alias(arrival_date_text=KeyTextTransform("arrival_date", "details")).filter(
            arrival_date_text__regex=r"^\d{4}-\d{2}-\d{2}$"
        )
        if query.arrival_from:
            rows = rows.filter(arrival_date_text__gte=query.arrival_from.isoformat())
        if query.arrival_to:
            rows = rows.filter(arrival_date_text__lte=query.arrival_to.isoformat())
    if query.first_day:
        first_missing = Q(**{f"details__{DAY_ONE}__isnull": True})
        has_project_training = Q(
            details__training_flow="project_v1", project_training__isnull=False
        )
        pending_legacy = first_missing & (
            ~Q(details__first_day_status="培训中") | Q(details__first_day_status__isnull=True)
        )
        outcomes = {
            "training": Q(details__training_flow="project_v1", project_training__state="training")
            | (first_missing & Q(details__first_day_status="培训中") & ~has_project_training),
            "pending": pending_legacy
            & ~has_project_training
            & (
                Q(details__training_flow__isnull=True)
                | ~Q(details__training_flow="project_v1")
                | Q(details__first_day_status="待确定")
                | Q(details__first_day_status__isnull=True)
                | Q(details__first_day_status="")
            ),
            "pre_abandoned": first_missing
            & Q(details__first_day_status="岗前培训中放弃")
            & ~has_project_training,
            "abandoned": first_missing
            & Q(details__first_day_status__startswith="放弃到岗")
            & ~has_project_training,
            "passed": Q(**{f"details__{DAY_ONE}__has_key": "passed_date"})
            | Q(**{f"details__{DAY_TWO}__has_key": "passed_date"})
            | Q(details__training_flow="project_v1", project_training__state="passed")
            | (
                Q(details__training_flow="project_v1", details__first_day_status="通过")
                & ~has_project_training
            ),
            "eliminated": Q(**{f"details__{DAY_ONE}__outcome": "eliminated"})
            | Q(**{f"details__{DAY_TWO}__outcome": "eliminated"})
            | Q(details__training_flow="project_v1", project_training__state="eliminated")
            | (
                Q(details__training_flow="project_v1", details__first_day_status="淘汰")
                & ~has_project_training
            ),
        }
        rows = rows.filter(outcomes[query.first_day])
    if query.result:
        if query.result == "pending":
            rows = rows.filter(**{f"details__{DAY_TWO}__isnull": True})
        elif query.result == "passed":
            rows = rows.filter(**{f"details__{DAY_TWO}__has_key": "passed_date"})
        else:
            rows = rows.filter(**{f"details__{DAY_TWO}__outcome": query.result})
    number_scope_digest = integration_services.active_candidate_number_scope_digest()
    matched_checkout = TrainingCheckout.objects.filter(
        candidate_id=OuterRef("pk"), match_state="matched"
    )
    rows = rows.annotate(has_matched_checkout=Exists(matched_checkout))
    from .project_training import training_projections
    from .project_training_periods import current_policy_days_map

    page = list(
        rows.order_by("-pk")[(query.page - 1) * query.page_size : query.page * query.page_size]
    )
    actor_perms = _actor_permissions(actor)
    intake_ids = (
        _material_intake_ids([candidate.pk for candidate in page])
        if scope is None and actor_perms["material_review"]
        else {}
    )
    member_projects = None
    if scope is not None:
        from modules.annotation.services import member_project_ids

        member_projects = set(member_project_ids(actor, "training_assess"))
    policy_days = current_policy_days_map(
        [candidate.training_project_id for candidate in page if candidate.training_project_id]
    )
    subsidies = subsidy_projections(actor, {candidate.pk: candidate.details for candidate in page})
    project_trainings = training_projections(
        actor,
        [candidate for candidate in page if candidate.details.get("training_flow") == "project_v1"],
    )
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
                configured_training_days=(
                    policy_days.get(candidate.training_project_id)
                    if candidate.training_project_id
                    else (3 if candidate.training_department_id else None)
                ),
                actor_perms=actor_perms,
                project_training=project_trainings.get(candidate.pk),
                project_training_loaded=True,
                member_projects=member_projects,
                material_intake_id=intake_ids.get(candidate.pk),
                material_intake_loaded=True,
            )
            for candidate in page
        ],
    }


def candidate_detail(actor, candidate_id, *, refresh_source=False):
    rows, scope = _candidate_query(actor)
    candidate = rows.filter(pk=candidate_id).first()
    if candidate is None:
        if scope is not None:
            raise PermissionDenied
        raise HttpError(404, "未找到候选人")
    source = candidate.formal_source if _is_formal(candidate) else None
    snapshot = canonical_snapshot(source.snapshot) if source else {}
    read = {"state": "cached", "read_at": source.last_success_at if source else None}
    mapping_version = source.mapping_version if source else None
    live_salary = False
    if refresh_source and source:
        requested_person_id = None
        live_identity_matches = False
        if iam.business_permissions_enabled():
            requested_person_id = candidate_salary_person_id(actor, candidate)
        try:
            live = integration_services.read_candidate_source(source.source, source.record_id)
            latest = live["snapshot"]
            # Project viewers cannot gain a new source scope during a live read.
            if scope is not None and any(
                latest.get(key) != snapshot.get(key) for key in ("project", "department")
            ):
                raise ValueError("candidate_scope_changed")
            if all(
                snapshot.get(key) and latest.get(key) and snapshot[key] != latest[key]
                for key in ("name", "recruitment_number")
            ):
                raise ValueError("candidate_identity_conflict")
            live_identity_matches = salary_source_matches(candidate, latest)
            snapshot = {**snapshot, **latest}
            mapping_version = live["mapping_version"]
            read = {"state": "live", "read_at": live["read_at"]}
        except ValueError as exc:
            code = str(exc)
            read = {
                **read,
                "state": "failed",
                "error_code": code
                if re.fullmatch(r"candidate_[a-z_]{1,64}", code)
                else "candidate_source_unavailable",
            }
        with transaction.atomic():
            # Pin the source we actually read. The row lock also clears GET-scoped IAM
            # decisions made before I/O, including grants that expired without a write.
            same_source = CandidateSourceRecord.objects.select_for_update().filter(
                pk=source.pk,
                candidate_id=candidate_id,
                source=source.source,
                record_id=source.record_id,
            )
            if not same_source.exists():
                raise PermissionDenied
            actor = get_user_model().objects.get(pk=actor.pk)
            rows, scope = _candidate_query(actor)
            candidate = rows.filter(pk=candidate_id).first()
            if candidate is None:
                raise PermissionDenied
            source = candidate.formal_source
            live_salary = (
                requested_person_id is not None
                and live_identity_matches
                and salary_source_matches(candidate, snapshot)
                and candidate_salary_person_id(actor, candidate) == requested_person_id
            )
    from .project_training_periods import current_policy_days_map

    policy_days = (
        current_policy_days_map([candidate.training_project_id])
        if candidate.training_project_id
        else {}
    )
    actor_perms = _actor_permissions(actor)
    intake_ids = (
        _material_intake_ids([candidate.pk])
        if scope is None and actor_perms["material_review"]
        else {}
    )
    subsidies = subsidy_projections(actor, {candidate.pk: candidate.details})
    row = _row(
        actor,
        candidate,
        scope,
        number_scope_digest=integration_services.active_candidate_number_scope_digest(),
        subsidy=subsidies.get(candidate.pk),
        configured_training_days=(
            policy_days.get(candidate.training_project_id)
            if candidate.training_project_id
            else (3 if candidate.training_department_id else None)
        ),
        actor_perms=actor_perms,
        material_intake_id=intake_ids.get(candidate.pk),
        material_intake_loaded=True,
    )
    attachments = scope is None and actor_perms["material_review"]
    granular = iam.business_permissions_enabled()
    if granular:
        salary = (
            live_salary
            if refresh_source and source
            else candidate_salary_person_id(actor, candidate) is not None
        )
    else:
        salary = actor.has_perm("payroll.view_current_position_costs")
    values = visible_snapshot(
        snapshot,
        candidate_id=candidate_id,
        attachments=attachments,
        salary=salary,
        granular=granular,
    )
    summary = onboarding_summary(actor, candidate, row)
    return {
        **row,
        "training_schedule": None
        if candidate.details.get("training_flow") == "project_v1"
        else _training_schedule(
            candidate.details, candidate.details.get("local_training", {}).get("schedule")
        ),
        "source": values if source else None,
        "workExperienceSummary": candidate.work_experience_summary or None,
        "source_read": read,
        "mapping_version": mapping_version,
        "number_verified_at": source.number_verified_at if source else None,
        "training_scope_version": (
            training_scope_review_version(candidate) if source and row["can_assign_scope"] else None
        ),
        "detail_groups": detail_groups(
            candidate,
            row,
            values,
            attachments=attachments,
            salary=salary,
            onboarding=summary,
            granular=granular,
        ),
    }


def candidate_attachment(actor, candidate_id, field, key):
    from modules.integration.services import read_candidate_attachment

    from ..candidate_fields import ATTACHMENT_KEYS

    rows, scope = _candidate_query(actor)
    candidate = rows.filter(pk=candidate_id).first()
    if candidate is None or scope is not None or not permits_material_review(actor):
        raise PermissionDenied
    if field not in ATTACHMENT_KEYS or not _is_formal(candidate):
        raise HttpError(404, "未找到候选人附件")
    source = candidate.formal_source
    try:
        result = read_candidate_attachment(source.source, source.record_id, field, key)
    except ValueError:
        raise HttpError(503, "候选人附件暂时无法读取，请刷新详情后重试") from None
    actor = get_user_model().objects.get(pk=actor.pk)
    rows, scope = _candidate_query(actor)
    if (
        not rows.filter(pk=candidate_id).exists()
        or scope is not None
        or not permits_material_review(actor)
    ):
        raise PermissionDenied
    return result
