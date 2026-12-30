"""Formal onboarding admission uses only the facts attached to this specific case."""

import re
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.iam.models import FeishuIdentity
from modules.integration import services as integration
from modules.organization import services as organization

from ..material_intake_form import effective_material_fields, saved_material_check
from ..models import (
    Candidate,
    CandidateNumberReservation,
    OnboardingAccountRequest,
    OnboardingMaterialIntake,
    OnboardingMaterialOfferSource,
    OnboardingMaterialReceipt,
    PendingOnboarding,
    Person,
)
from .assignment_write import replace_assignment
from .candidate_numbers import (
    FORMAL_SOURCE_KEY,
    NumberOwnershipConflict,
    lock_number_counter,
    mce_sequence,
    transfer_formal_number,
)
from .candidate_sample_supplement import lock_local_candidate_updates
from .candidate_training import _within_training_scope, recruitment_number_verified
from .formal_candidate_intake import formal_training_scope_confirmed
from .local_onboarding_account import (
    _preparation_facts,
    _preparation_targets,
    _visible_local_onboarding,
    _visible_onboarding_people,
)
from .onboarding_access import (
    _permits_configured_action,
    authorize_onboarding_action,
    onboarding_case_scope,
)
from .onboarding_registration_receipts import RECEIPT, original_registered_person

SHANGHAI = ZoneInfo("Asia/Shanghai")


@dataclass
class Admission:
    blockers: list[str] = field(default_factory=list)
    candidate: Candidate | None = None
    reservation: CandidateNumberReservation | None = None
    submission: OnboardingMaterialIntake | None = None
    targets: dict = field(default_factory=dict)
    number_verified: bool = False


def _candidate(row):
    source_key = row.details.get("formal_candidate_source")
    if not isinstance(source_key, str) or not FORMAL_SOURCE_KEY.fullmatch(source_key):
        return None
    return (
        Candidate.objects.select_related("formal_source", "training_project")
        .filter(source_key=source_key)
        .first()
    )


def _stopped(row):
    if row.details.get("training_terminated_at"):
        return "training_terminated"
    if (
        row.details.get("local_exit")
        or row.status != "ACTIVE"
        or row.person_id
        and (row.person.status != "ACTIVE" or row.person.employment_status in ("LEFT", "LEAVING"))
    ):
        return "exited"
    account = row.details.get("feishu_account", {})
    if (
        row.details.get("local_account", {}).get("abandoned_at")
        or account.get("activation_timeout") == "abandoned"
        or account.get("abandonment_evidence")
    ):
        return "abandoned"
    if _preparation_facts(row)["hiring_intent"] == "DECLINED":
        return "hiring_declined"
    return None


def _confirmed_activation(row, source):
    account = row.details.get("feishu_account", {})
    if account.get("activation_status") != "activated":
        return "account_activation"
    # The verified directory reader writes both ends of the observation.
    try:
        started = parse_datetime(account.get("read_started_at") or "")
        checked = parse_datetime(account.get("checked_at") or "")
    except (TypeError, ValueError):
        return "activation_unverified"
    if (
        not started
        or not checked
        or timezone.is_naive(started)
        or timezone.is_naive(checked)
        or not started <= checked <= timezone.now()
    ):
        return "activation_unverified"
    if source is None:
        return "account_identity"
    try:
        app, tenant = integration.onboarding_provisioning_directory(source.source)
    except integration.FeishuError:
        return "account_directory"
    open_id = account.get("open_id")
    identity = {"app_id": app, "tenant_key": tenant, "employee_no": row.details.get("employee_no")}
    if (
        not isinstance(open_id, str)
        or not re.fullmatch(r"ou_[A-Za-z0-9_-]{1,125}", open_id)
        or not identity["employee_no"]
        or any(account.get(k) != value for k, value in identity.items())
    ):
        return "account_identity"
    known_identities = FeishuIdentity.objects.filter(app_id=app, tenant_key=tenant)
    if (
        known_identities.filter(open_id=open_id)
        .filter(
            ~Q(employee_no=identity["employee_no"])
            | Q(is_active=False)
            | Q(user__userpersonlink__isnull=False)
        )
        .exists()
        or known_identities.filter(employee_no=identity["employee_no"])
        .exclude(open_id=open_id)
        .exists()
    ):
        return "account_identity"
    job = getattr(row, "account_request", None)
    if job and any(
        getattr(job, k) and getattr(job, k) != value
        for k, value in {**identity, "open_id": open_id}.items()
    ):
        return "account_identity"
    if (
        PendingOnboarding.objects.exclude(pk=row.pk)
        .filter(
            details__feishu_account__app_id=app,
            details__feishu_account__tenant_key=tenant,
            details__feishu_account__open_id=open_id,
        )
        .exists()
        or OnboardingAccountRequest.objects.exclude(onboarding=row)
        .filter(
            app_id=app,
            tenant_key=tenant,
            open_id=open_id,
        )
        .exists()
    ):
        return "account_identity"
    return None


def _source_facts(row, result):
    candidate = result.candidate
    source = getattr(candidate, "formal_source", None)
    number = row.details.get("recruitment_number")
    mce = row.details.get("employee_no")
    if (
        source is None
        or candidate.status != "ACTIVE"
        or str(candidate.pk) != str(row.details.get("local_training_candidate_id"))
        or candidate.source_key != f"feishu-candidate:{source.source}:{source.record_id}"
        or not source.last_success_at
        or source.issues
        or source.read_issue
        or not formal_training_scope_confirmed(candidate)
    ):
        result.blockers.append("identity")
    day = candidate.details.get("local_training", {}).get("day_2", {}) if candidate else {}
    if (
        not day.get("passed_date")
        or day.get("passed_date") != row.details.get("training_passed_date")
        or day.get("outcome") != "passed"
        or day.get("onboarding_id") != row.pk
        or day.get("onboarding_link_issue")
    ):
        result.blockers.append("training")
    if (
        source is not None
        and number
        and (
            number
            == candidate.details.get("recruitment_number")
            == source.snapshot.get("recruitment_number")
            and recruitment_number_verified(candidate)
            and not Candidate.objects.exclude(pk=candidate.pk)
            .filter(status="ACTIVE", details__recruitment_number=number)
            .exists()
            and not PendingOnboarding.objects.exclude(pk=row.pk)
            .filter(status="ACTIVE", details__recruitment_number=number)
            .exists()
        )
    ):
        result.number_verified = True
    else:
        result.blockers.append("recruitment_number")
    if candidate and mce and mce == candidate.details.get("employee_no"):
        result.reservation = CandidateNumberReservation.objects.filter(
            source_key=candidate.source_key,
            employee_no=mce,
            sequence=mce_sequence(mce),
            ownership_review={},
        ).first()
    if (
        result.reservation is None
        or result.reservation.person_id is not None
        or (mce and Person.objects.filter(employee_no=mce).exists())
    ):
        result.blockers.append("number_owner")
    name = source.snapshot.get("name") if source else None
    if not isinstance(name, str) or not name.strip():
        if "identity" not in result.blockers:
            result.blockers.append("identity")
    elif Person.objects.filter(name=name.strip()).exists():
        result.blockers.append("historical_name")
    return source, name


@sensitive_variables()
def _submission_facts(row, result, name, *, lock):
    number = row.details.get("recruitment_number")
    intakes = (
        OnboardingMaterialIntake.objects.filter(
            receipt__onboarding=row,
            submitted_at__isnull=False,
        )
        .select_related("receipt", "offer_source")
        .order_by("pk")
    )
    if lock:
        intakes = intakes.select_for_update(of=("self", "receipt"))
    matches = list(intakes[:2])
    if not matches:
        result.blockers.append("personal_data")
        return
    if len(matches) != 1:
        result.blockers.append("material_binding")
        return
    intake = matches[0]
    receipt = intake.receipt
    candidate = result.candidate
    if (
        not number
        or candidate is None
        or receipt.candidate_id != candidate.pk
        or receipt.match_status != OnboardingMaterialReceipt.MatchStatus.MATCHED
        or receipt.match_issue
        or receipt.bound_person_id is not None
        or number != receipt.recruitment_number
        or number != intake.recruitment_number
        or intake.candidate_id not in (None, candidate.pk)
        or receipt.source_submission_key != f"public-form:{intake.pk}"
        or (
            intake.offer_source_id
            and (
                not intake.offer_source.is_active
                or intake.offer_source.recruitment_number != number
            )
        )
        or OnboardingMaterialReceipt.objects.exclude(pk=receipt.pk)
        .filter(recruitment_number=number)
        .exists()
        or OnboardingMaterialOfferSource.objects.filter(
            recruitment_number=number, is_active=True
        ).count()
        > 1
    ):
        result.blockers.append("material_binding")
        return
    result.submission = intake
    if saved_material_check(intake)["state"] != "COMPLETE":
        result.blockers.append("personal_data")
    submitted_name = intake.materials.get("name") if isinstance(intake.materials, dict) else None
    if (
        isinstance(name, str)
        and isinstance(submitted_name, str)
        and submitted_name.strip() != name.strip()
    ):
        result.blockers.append("material_identity")


def _assessment(row, *, lock=False):
    result = Admission(candidate=_candidate(row))
    stop = _stopped(row)
    if stop:
        result.blockers.append(stop)
    facts = _preparation_facts(row)
    if facts["hiring_intent"] != "CONFIRMED" and stop != "hiring_declined":
        result.blockers.append("hiring_intent")
    source, name = _source_facts(row, result)
    account_issue = _confirmed_activation(row, source)
    if account_issue:
        result.blockers.append(account_issue)
    _submission_facts(row, result, name, lock=lock)
    result.targets = _preparation_targets(facts)
    result.blockers.extend(key for key, value in result.targets.items() if value is None)
    return result


def may_retry_registration(actor):
    return actor.is_active and _permits_configured_action(actor, "hr.create_person")


def registration_projection(row, *, candidate_details, may_retry, can_open_person):
    receipt = row.details.get(RECEIPT, {})
    person_id = original_registered_person(row) if row.person_id else None
    stopped = _stopped(row)
    if row.person_id:
        blockers = [stopped] if stopped else [] if person_id else ["existing_binding"]
        verified = bool(person_id)
    else:
        assessment = _assessment(row)
        blockers, verified = assessment.blockers, assessment.number_verified
    failed = receipt.get("state") == "failed" and not person_id
    if failed:
        blockers = [*blockers, "save_failed"]
    return {
        "registration_completed": bool(person_id),
        **(
            {
                "person_name": candidate_details.get("name"),
                "employee_no": candidate_details.get("employee_no"),
            }
            if row.person_id and not person_id
            else {}
        ),
        "registration_blockers": blockers,
        "recruitment_link_verified": verified,
        "formal_registration": {
            "version": row.updated_at.isoformat(timespec="microseconds"),
            "state": "registered"
            if person_id
            else "failed"
            if failed
            else "waiting"
            if blockers
            else "ready",
            "can_retry": bool(
                may_retry
                and not row.person_id
                and not stopped
                and not set(blockers) - {"save_failed"}
            ),
            "person_id": person_id if can_open_person else None,
        },
    }


def _store(row, *, state, blockers=(), person=None, receipt=None):
    previous = row.details.get(RECEIPT, {})
    outcome = {"state": state, "blockers": list(blockers)}
    if person:
        outcome.update(person_id=person.pk, receipt_id=receipt.pk)
    changed = outcome != previous
    fields = ["registration_due_at"]
    row.registration_due_at = None
    if changed:
        row.details = {**row.details, RECEIPT: outcome}
        fields.extend(["details", "updated_at"])
    if person:
        row.person = person
        fields.append("person")
    row.save(update_fields=fields)
    return changed


def _create_profile(row, actor, facts):
    from .personnel_summary import confirmed_candidate_dates, special_plan_labels

    targets = facts.targets
    department = targets["department"]
    training_start = confirmed_candidate_dates(facts.candidate)
    employment_type = _preparation_facts(row)["employment_type"] or ""
    person = Person.objects.create(
        employee_no=facts.reservation.employee_no,
        name=facts.candidate.formal_source.snapshot["name"].strip(),
        person_type="INTERNAL",
        company_id=department.company_id,
        work_location_ref=targets["work_location"],
        hire_date=training_start,
        probation_start_date=training_start,
        first_work_date=training_start,
        special_plans=special_plan_labels(facts.candidate.details.get("training_plan")) or [],
        employment_type=employment_type,
        probation_status=(
            Person.ProbationStatus.PROBATION
            if employment_type == "FULL_TIME"
            else Person.ProbationStatus.UNKNOWN
        ),
        employment_status=Person.EmploymentStatus.PENDING_ONBOARDING,
    )
    transfer_formal_number(facts.reservation, source_key=facts.candidate.source_key, person=person)
    replace_assignment(
        actor=actor,
        person=person,
        current=None,
        company=department.company,
        department=department,
        position=targets["position"],
        manager=targets["manager"],
        date=timezone.localdate(timezone=SHANGHAI),
        reason="正式入职清单建档",
    )
    if actor is not None and not _visible_onboarding_people(actor).filter(pk=person.pk).exists():
        raise PermissionDenied
    receipt = facts.submission.receipt
    receipt.bound_person = person
    receipt.save(update_fields=["bound_person", "updated_at"])
    _store(row, state="registered", person=person, receipt=receipt)
    from .formal_onboarding_signing import consume_stored_signature
    from .person_contact_identity import sync_person_identity_from_hr
    from .work_experience import carry_candidate_work_experience

    submitted_fields = effective_material_fields(facts.submission)
    sync_person_identity_from_hr(
        person_id=person.pk,
        id_number=str(submitted_fields.get("identity_number") or ""),
        actor=actor,
        overwrite=False,
    )
    carry_candidate_work_experience(facts.candidate, person.pk)
    consume_stored_signature(row)
    person_pk = person.pk
    transaction.on_commit(lambda: integration.request_auto_person_link([person_pk]), robust=True)
    return person.pk


def _audit(row, actor, result):
    record_business_operation(
        actor=actor,
        action="onboarding.formal_registration_" + result["state"],
        object_type="pending_onboarding",
        object_id=row.pk,
        after={**result, "trigger": "manual" if actor is not None else "automatic"},
    )


@transaction.atomic
def process_registration(onboarding_id, *, actor=None, expected_version=None):
    if not settings.HR_ONBOARDING_ENABLED:
        if actor is None:
            return None
        raise HttpError(404, "正式入职办理尚未启用")
    if actor is not None:
        authorize_onboarding_action(actor, "hr.view_pendingonboarding")
        if not may_retry_registration(actor):
            raise PermissionDenied
    lock_local_candidate_updates()
    organization.lock_structure_mutation()
    lock_number_counter()
    rows = PendingOnboarding.objects.filter(details__has_key="formal_candidate_source")
    if actor is not None:
        visible, _ = _visible_local_onboarding(actor, write=True)
        rows = rows.filter(pk__in=visible.values("pk"))
    row = rows.select_for_update().filter(pk=onboarding_id).first()
    if row is None:
        if actor is None:
            return None
        raise HttpError(404, "未找到可办理的正式入职清单")
    if actor is None and row.registration_due_at is None:
        return None
    if actor is not None:
        candidate = _candidate(row)
        if candidate is None or not _within_training_scope(
            actor, candidate, onboarding_case_scope(actor), write=True, lock=True
        ):
            raise HttpError(404, "未找到可办理的正式入职清单")
        if _stopped(row):
            raise HttpError(409, "本次入职已停止，请核对清单记录")
    if row.person_id:
        if actor is None:
            PendingOnboarding.objects.filter(pk=row.pk).update(registration_due_at=None)
            return None
        if person_id := original_registered_person(row):
            return {"state": "registered", "blockers": [], "person_id": person_id}
        raise HttpError(409, "已有人员关联与本次建档凭据不符，请核对原清单")
    if actor is not None and expected_version != row.updated_at:
        raise HttpError(409, "办理记录已变化，请刷新入职清单后重试")
    try:
        with transaction.atomic():
            facts = _assessment(row, lock=True)
            if not facts.blockers:
                person_id = _create_profile(row, actor, facts)
                result = {"state": "registered", "blockers": [], "person_id": person_id}
                _audit(row, actor, result)
                return result
    except (DatabaseError, NumberOwnershipConflict) as exc:
        row.refresh_from_db()
        conflict = isinstance(exc, NumberOwnershipConflict)
        result = {
            "state": "waiting" if conflict else "failed",
            "blockers": ["number_owner" if conflict else "save_failed"],
        }
    else:
        result = {"state": "waiting", "blockers": facts.blockers}
    changed = _store(row, **result)
    if changed or actor is not None:
        _audit(row, actor, result)
    return result


def schedule_registration(onboarding_id):
    """Save the work alongside the triggering fact; a sweeper recovers lost commit callbacks."""
    if not onboarding_id or not settings.HR_ONBOARDING_ENABLED:
        return
    if PendingOnboarding.objects.filter(
        pk=onboarding_id,
        status="ACTIVE",
        person__isnull=True,
        details__has_key="formal_candidate_source",
    ).update(registration_due_at=timezone.now()):
        from ..services import process_formal_onboarding_registration

        transaction.on_commit(
            lambda: process_formal_onboarding_registration(onboarding_id), robust=True
        )


def recover_registrations():
    if not settings.HR_ONBOARDING_ENABLED:
        return 0
    from ..services import process_formal_onboarding_registration

    ids = list(
        PendingOnboarding.objects.filter(status="ACTIVE", registration_due_at__lte=timezone.now())
        .order_by("registration_due_at", "pk")
        .values_list("pk", flat=True)[:100]
    )
    for pk in ids:
        process_formal_onboarding_registration(pk)
    return len(ids)
