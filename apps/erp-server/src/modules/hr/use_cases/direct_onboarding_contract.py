"""Process a verified single-contract onboarding request in the background."""

import logging
from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256
from time import monotonic
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import CharField, Exists, F, OuterRef, Q
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.integration import services as integration_services
from modules.integration.direct_contract_types import (
    DirectContractNonCreationEvidence,
    DirectContractResult,
)

from ..models import EmploymentContract, PendingOnboarding, Person
from ..onboarding_policy import ContractLaunchDecision, decide_contract_launch
from .candidate_sample_supplement import lock_local_candidate_updates
from .onboarding_access import permits_contract_action, permits_onboarding_action

SOURCE = "fadada_direct"
FOLLOWUP_INTERVAL = timedelta(minutes=5)
FOLLOWUP_BATCH_SIZE = 100
UNCERTAIN_STATES = frozenset({"launch_pending", "needs_review"})
RETRY_READY = "retry_ready"
logger = logging.getLogger("modules.hr.onboarding")


def _queue_pending_direct_launches(now):
    from ..services import request_direct_onboarding_contract

    later_case = PendingOnboarding.objects.filter(
        person_id=OuterRef("person_id"), status="ACTIVE", pk__gt=OuterRef("pk")
    )
    approved_retry = EmploymentContract.objects.annotate(
        case_ref=KeyTextTransform("onboarding_id", "details"),
        person_ref=KeyTextTransform("person_id", "details"),
        contract_ref=Cast("pk", CharField()),
    ).filter(
        status="ACTIVE",
        details__source=SOURCE,
        details__state=RETRY_READY,
        case_ref=Cast(OuterRef("pk"), CharField()),
        person_ref=Cast(OuterRef("person_id"), CharField()),
        contract_ref=OuterRef("direct_contract_ref"),
    )
    eligible = (
        PendingOnboarding.objects.annotate(
            direct_contract_ref=KeyTextTransform("direct_contract_id", "details")
        )
        .filter(
            status="ACTIVE",
            person__status="ACTIVE",
            person__employment_status=Person.EmploymentStatus.PENDING_ONBOARDING,
            details__feishu_account__activation_status="activated",
        )
        .exclude(details__has_key="local_exit")
        .filter(~Q(details__has_key="direct_contract_id") | Exists(approved_retry))
        .exclude(details__local_account__abandoned_at__isnull=False)
        .filter(~Exists(later_case))
        .filter(Q(next_contract_launch_at__isnull=True) | Q(next_contract_launch_at__lte=now))
    )
    ids = list(
        eligible.order_by(F("next_contract_launch_at").asc(nulls_first=True), "pk")
        .select_for_update(of=("self",), skip_locked=True)
        .values_list("pk", flat=True)[:FOLLOWUP_BATCH_SIZE]
    )
    if ids:
        PendingOnboarding.objects.filter(pk__in=ids).update(
            next_contract_launch_at=now + FOLLOWUP_INTERVAL
        )
    for onboarding_id in ids:
        request_direct_onboarding_contract(onboarding_id)
    return len(ids)


@transaction.atomic
def queue_direct_contract_followups():
    from ..services import request_direct_onboarding_contract

    if not settings.FADADA_ONBOARDING_PROVIDER_FACTORY:
        return 0
    provider = integration_services.get_direct_contract_provider()
    if provider is None:
        return 0
    supports_contract_number = getattr(provider, "supports_contract_number", True)
    now = timezone.now()
    current_onboardings = (
        PendingOnboarding.objects.annotate(
            case_key=Cast("pk", CharField()),
            contract_key=KeyTextTransform("direct_contract_id", "details"),
        )
        .filter(
            case_key=OuterRef("case_key"),
            contract_key=OuterRef("contract_key"),
            status="ACTIVE",
            person__status="ACTIVE",
            person__employment_status__in=(
                Person.EmploymentStatus.PENDING_ONBOARDING,
                Person.EmploymentStatus.EMPLOYED,
            ),
        )
        .exclude(details__has_key="local_exit")
        .exclude(details__local_account__abandoned_at__isnull=False)
    )
    pending_people = current_onboardings.filter(
        person__employment_status=Person.EmploymentStatus.PENDING_ONBOARDING
    )
    archived_needs_followup = Q(details__state="archived") & Exists(pending_people)
    if supports_contract_number:
        archived_needs_followup |= Q(details__state="archived") & ~Q(
            details__contract_number__gt=""
        )
    contracts = list(
        EmploymentContract.objects.filter(
            status="ACTIVE", details__source=SOURCE, details__has_key="task_id"
        )
        .exclude(details__task_id__in=[None, ""])
        .annotate(
            case_key=KeyTextTransform("onboarding_id", "details"),
            contract_key=Cast("pk", CharField()),
        )
        .filter(Exists(current_onboardings))
        .filter(Q(details__state__in=["launched", "signed"]) | archived_needs_followup)
        .filter(Q(next_followup_at__isnull=True) | Q(next_followup_at__lte=now))
        .order_by(F("next_followup_at").asc(nulls_first=True), "pk")
        .select_for_update(skip_locked=True)[:FOLLOWUP_BATCH_SIZE]
    )
    if contracts:
        EmploymentContract.objects.filter(pk__in=[contract.pk for contract in contracts]).update(
            next_followup_at=now + FOLLOWUP_INTERVAL
        )
    for contract in contracts:
        request_direct_onboarding_contract(int(contract.case_key), followup_only=True)
    return len(contracts) + _queue_pending_direct_launches(now)


def _contract_step(onboarding_id, contract_id, step, action, *args):
    started = monotonic()
    fields = (onboarding_id, contract_id, step)
    try:
        result = action(*args)
    except Exception:
        logger.warning(
            "onboarding_contract onboarding_id=%s contract_id=%s step=%s "
            "result=failed elapsed_ms=%d",
            *fields,
            (monotonic() - started) * 1000,
        )
        raise
    logger.info(
        "onboarding_contract onboarding_id=%s contract_id=%s step=%s "
        "result=completed elapsed_ms=%d",
        *fields,
        (monotonic() - started) * 1000,
    )
    return result


def _lock_current_onboarding(onboarding_id):
    row = PendingOnboarding.objects.select_for_update().filter(pk=onboarding_id).first()
    if (
        row is None
        or row.status != "ACTIVE"
        or row.person_id is None
        or row.details.get("local_exit")
        or row.details.get("local_account", {}).get("abandoned_at")
    ):
        return None
    person = Person.objects.select_for_update().get(pk=row.person_id)
    if (
        person.status != "ACTIVE"
        or (
            person.employment_status != Person.EmploymentStatus.PENDING_ONBOARDING
            and not (
                person.employment_status == Person.EmploymentStatus.EMPLOYED
                and row.details.get("direct_contract_id")
            )
        )
        or PendingOnboarding.objects.filter(
            person_id=person.pk, status="ACTIVE", pk__gt=row.pk
        ).exists()
    ):
        return None
    row.person = person
    return row


def _apply_verified_signature(row, contract):
    from .formal_onboarding_signing import apply_verified_person_signature, eligible_direct_result

    if row.details.get("formal_candidate_source") and (
        contract.details.get("formal_task_completed") is not True
        or not eligible_direct_result(row, contract.details.get("task_id"))
    ):
        return
    applied = apply_verified_person_signature(
        row, action="onboarding.direct_signature_applied", proof={"contract_id": contract.pk}
    )
    if applied and row.details.get("direct_contract_status") != "signed":
        row.details = {**row.details, "direct_contract_status": "signed"}
        row.save(update_fields=["details", "updated_at"])


def _matches_onboarding_contract(contract, row):
    return (
        contract is not None
        and contract.status == "ACTIVE"
        and contract.details.get("source") == SOURCE
        and contract.details.get("person_id") == row.person_id
        and contract.details.get("onboarding_id") == row.pk
    )


@transaction.atomic
def _claim(onboarding_id, preparation):
    lock_local_candidate_updates()
    row = _lock_current_onboarding(onboarding_id)
    if row is None:
        return "stopped", None, None
    contract_id = row.details.get("direct_contract_id")
    contract = None
    if contract_id is not None:
        contract = EmploymentContract.objects.select_for_update().filter(pk=contract_id).first()
        if not _matches_onboarding_contract(contract, row):
            return "needs_review", None, None
        stored_time = contract.details.get("signed_at")
        if (
            contract.details["state"] in {"signed", "archived"}
            and contract.details.get("task_id")
            and row.details.get("direct_contract_status") == "signed"
            and isinstance(stored_time, str)
        ):
            try:
                signed_at = parse_datetime(stored_time)
            except ValueError:
                signed_at = None
            if signed_at is not None and timezone.is_aware(signed_at):
                _apply_verified_signature(row, contract)
        if (
            row.details.get("formal_candidate_source")
            and contract.details["state"] in {"signed", "archived"}
            and contract.details.get("formal_task_completed") is not True
        ):
            return "launched", contract.pk, contract.details
        if contract.details["state"] != RETRY_READY:
            return contract.details["state"], contract.pk, contract.details
        if contract.details.get("task_id") or not any(
            item["reference"] == contract.details.get("reference")
            for item in _retry_confirmations(contract)
        ):
            return "needs_review", contract.pk, contract.details

    if preparation is None or preparation.person_id != row.person_id:
        return "waiting", None, None
    decision = decide_contract_launch(
        current_onboarding=True,
        account_activated=(
            preparation.account_activated
            and row.details.get("feishu_account", {}).get("activation_status") == "activated"
        ),
        signing_materials_ready=preparation.materials_ready,
        signing_configuration_verified=preparation.configuration_verified,
        has_unresolved_attempt=preparation.existing_task,
    )
    if decision != ContractLaunchDecision.LAUNCH:
        if contract is not None and decision == ContractLaunchDecision.RECONCILE:
            contract.details = {
                **contract.details,
                "state": "needs_review",
                "retry_blocked_reason": "existing_task",
            }
            contract.save(update_fields=["details", "updated_at"])
        return (
            ("needs_review" if decision == ContractLaunchDecision.RECONCILE else "waiting"),
            None,
            None,
        )

    if not preparation.template_payload.get("signTemplateId"):
        return "waiting", None, None
    details = {
        **(contract.details if contract else {}),
        "source": SOURCE,
        "onboarding_id": row.pk,
        "person_id": row.person_id,
        "reference": uuid4().hex,
        "state": "launch_pending",
        "launch_claimed_at": timezone.now().isoformat(),
    }
    if contract is None:
        contract = EmploymentContract.objects.create(details=details)
        row.details = {**row.details, "direct_contract_id": contract.pk}
        row.save(update_fields=["details", "updated_at"])
    else:
        contract.details = details
        contract.save(update_fields=["details", "updated_at"])
    return "claimed", contract.pk, details


@transaction.atomic
def _record_launch(contract_id, reference, task_id):
    contract = EmploymentContract.objects.select_for_update().get(pk=contract_id)
    if (
        contract.details.get("state") != "launch_pending"
        or contract.details.get("reference") != reference
        or contract.details.get("task_id")
    ):
        return
    contract.details = {
        **contract.details,
        "state": "launched" if task_id else "needs_review",
        "task_id": task_id,
    }
    contract.save(update_fields=["details", "updated_at"])


def permits_direct_recovery(actor):
    return permits_onboarding_action(actor, "hr.change_pendingonboarding") and (
        permits_contract_action(actor, "hr.change_employmentcontract")
    )


def recover_direct_contract(actor, onboarding_id, *, task_id, reason):
    from .local_onboarding_account import _visible_local_onboarding

    if not permits_direct_recovery(actor):
        raise PermissionDenied
    task_id, reason = task_id.strip(), reason.strip()
    if not task_id or not reason:
        raise HttpError(422, "请填写法大大任务编号和核对依据")
    rows, _ = _visible_local_onboarding(actor, write=True)
    row = rows.filter(pk=onboarding_id).first()
    if row is None:
        raise HttpError(404, "未找到可办理的入职记录")
    contract = EmploymentContract.objects.filter(pk=row.details.get("direct_contract_id")).first()
    if not _matches_onboarding_contract(contract, row):
        raise HttpError(409, "本次办理没有可恢复的发起记录")
    state = contract.details.get("state")
    if state not in UNCERTAIN_STATES:
        if contract.details.get("task_id") == task_id:
            return True
        raise HttpError(409, "本次办理已关联其他任务或不可核对")
    provider = integration_services.get_direct_contract_provider()
    if provider is None:
        raise HttpError(503, "法大大连接尚未配置")
    try:
        result = _contract_step(
            onboarding_id, contract.pk, "verify_recovery_task", provider.read_result, task_id
        )
    except Exception:
        raise HttpError(503, "暂时无法核对法大大任务，请稍后重试") from None
    return _attach_recovered_task(actor, onboarding_id, contract.pk, task_id, result, reason)


@transaction.atomic
def _attach_recovered_task(actor, onboarding_id, contract_id, task_id, result, reason):
    from ..services import request_direct_onboarding_contract
    from .local_onboarding_account import _visible_local_onboarding

    if not permits_direct_recovery(actor):
        raise PermissionDenied
    visible, _ = _visible_local_onboarding(actor, write=True)
    if not visible.filter(pk=onboarding_id).exists():
        raise PermissionDenied

    row = _lock_current_onboarding(onboarding_id)
    contract = EmploymentContract.objects.select_for_update().filter(pk=contract_id).first()
    if (
        row is None
        or row.details.get("direct_contract_id") != contract_id
        or not _matches_onboarding_contract(contract, row)
    ):
        raise HttpError(409, "本次入职办理已变化，请刷新后核对")
    details = contract.details
    if details.get("task_id") == task_id and details.get("state") not in UNCERTAIN_STATES:
        return True
    if (
        details.get("state") not in UNCERTAIN_STATES
        or details.get("task_id")
        or not details.get("reference")
        or (
            not isinstance(result, DirectContractResult)
            or result.task_id != task_id
            or result.reference != details["reference"]
            or result.person_id != row.person_id
        )
        or (result.completed_at is not None and timezone.is_naive(result.completed_at))
        or EmploymentContract.objects.filter(details__source=SOURCE, details__task_id=task_id)
        .exclude(pk=contract_id)
        .exists()
    ):
        raise HttpError(409, "法大大任务与原发起请求或本次入职人员不匹配")
    contract.details = {**details, "task_id": task_id, "state": "launched"}
    contract.next_followup_at = None
    contract.save(update_fields=["details", "next_followup_at", "updated_at"])
    _record_result(contract_id, onboarding_id, result)
    record_business_operation(
        actor=actor,
        action="employment_contract.direct_task_recovered",
        object_type="employment_contract",
        object_id=contract_id,
        after={"person_id": row.person_id, "has_task": True},
        reason=reason,
    )
    request_direct_onboarding_contract(onboarding_id, followup_only=True)
    return True


def _retry_confirmations(contract):
    return contract.details.get("non_creation_confirmations", [])


def _may_confirm_non_creation(contract, reference):
    details = contract.details
    return (
        details.get("state") == "needs_review"
        and details.get("reference") == reference
        and not details.get("task_id")
    )


def approve_direct_contract_retry(actor, onboarding_id, *, reference, reason):
    from .local_onboarding_account import _visible_local_onboarding

    if not permits_direct_recovery(actor):
        raise PermissionDenied
    reference, reason = reference.strip(), reason.strip()
    if not reference or not reason:
        raise HttpError(422, "请填写核对依据")
    visible, _ = _visible_local_onboarding(actor, write=True)
    row = visible.filter(pk=onboarding_id).first()
    if row is None:
        raise HttpError(404, "未找到可办理的入职记录")
    contract = EmploymentContract.objects.filter(pk=row.details.get("direct_contract_id")).first()
    if not _matches_onboarding_contract(contract, row):
        raise HttpError(409, "未找到本次发起记录")
    if any(item["reference"] == reference for item in _retry_confirmations(contract)):
        return True
    if not _may_confirm_non_creation(contract, reference):
        raise HttpError(409, "原发起请求已变化或当前仍在发送，请刷新后核对")

    provider = integration_services.get_direct_contract_provider()
    verify = getattr(provider, "confirm_non_creation", None)
    if not callable(verify):
        raise HttpError(503, "法大大未配置可确认未创建任务的核验能力")
    try:
        evidence = _contract_step(
            onboarding_id, contract.pk, "confirm_non_creation", verify, reference
        )
    except Exception:
        raise HttpError(503, "暂时无法确认原请求结果，请稍后再核对") from None
    return _schedule_verified_retry(actor, onboarding_id, contract.pk, reference, evidence, reason)


@transaction.atomic
def _schedule_verified_retry(actor, onboarding_id, contract_id, reference, evidence, reason):
    from ..services import request_direct_onboarding_contract
    from .local_onboarding_account import _visible_local_onboarding

    if not permits_direct_recovery(actor):
        raise PermissionDenied
    visible, _ = _visible_local_onboarding(actor, write=True)
    if not visible.filter(pk=onboarding_id).exists():
        raise PermissionDenied
    row = _lock_current_onboarding(onboarding_id)
    contract = EmploymentContract.objects.select_for_update().filter(pk=contract_id).first()
    if (
        row is None
        or row.details.get("direct_contract_id") != contract_id
        or not _matches_onboarding_contract(contract, row)
    ):
        raise HttpError(409, "本次入职办理已变化，请刷新后核对")

    history = _retry_confirmations(contract)
    if any(item["reference"] == reference for item in history):
        return True
    if not _may_confirm_non_creation(contract, reference):
        raise HttpError(409, "原发起请求已变化，请刷新后核对")
    stored_claim = contract.details.get("launch_claimed_at")
    try:
        claimed_at = parse_datetime(stored_claim) if stored_claim else None
    except (TypeError, ValueError):
        claimed_at = None
    if stored_claim and (claimed_at is None or timezone.is_naive(claimed_at)):
        raise HttpError(409, "原发起时间异常，请刷新后核对")
    if (
        not isinstance(evidence, DirectContractNonCreationEvidence)
        or evidence.reference != reference
        or evidence.person_id != row.person_id
        or not isinstance(evidence.evidence_id, str)
        or not evidence.evidence_id.strip()
        or len(evidence.evidence_id) > 128
        or any(item["evidence_id"] == evidence.evidence_id for item in history)
        or not isinstance(evidence.confirmed_at, datetime)
        or timezone.is_naive(evidence.confirmed_at)
        or evidence.confirmed_at > timezone.now()
        or claimed_at
        and evidence.confirmed_at < claimed_at
    ):
        raise HttpError(409, "法大大尚未确认原请求未创建任务，暂不能重新发起")

    confirmation = {
        "reference": reference,
        "evidence_id": evidence.evidence_id,
        "confirmed_at": evidence.confirmed_at.isoformat(),
    }
    contract.details = {
        **contract.details,
        "state": RETRY_READY,
        "non_creation_confirmations": [*history, confirmation],
    }
    contract.save(update_fields=["details", "updated_at"])
    row.next_contract_launch_at = timezone.now()
    row.save(update_fields=["next_contract_launch_at", "updated_at"])
    record_business_operation(
        actor=actor,
        action="employment_contract.direct_retry_approved",
        object_type="employment_contract",
        object_id=contract.pk,
        after={
            "person_id": row.person_id,
            "launch_reference": reference,
            "provider_evidence_id": evidence.evidence_id,
            "provider_confirmed_at": evidence.confirmed_at,
        },
        reason=reason,
    )
    request_direct_onboarding_contract(onboarding_id)
    return True


@transaction.atomic
def _record_result(contract_id, onboarding_id, result: DirectContractResult):
    lock_local_candidate_updates()
    row = _lock_current_onboarding(onboarding_id)
    if row is None or row.details.get("direct_contract_id") != contract_id:
        return "stopped"
    contract = EmploymentContract.objects.select_for_update().filter(pk=contract_id).first()
    if not _matches_onboarding_contract(contract, row):
        return "needs_review"
    details = contract.details
    if (
        not details.get("task_id")
        or details["task_id"] != result.task_id
        or details.get("reference") != result.reference
        or row.person_id != result.person_id
    ):
        return "needs_review"
    if result.completed_at is not None and timezone.is_naive(result.completed_at):
        return "needs_review"

    formal = bool(row.details.get("formal_candidate_source"))
    if formal:
        from .formal_onboarding_signing import eligible_direct_result

        if not eligible_direct_result(row, result.task_id):
            return "needs_review"
    if details.get("signed_at") and (not formal or details.get("formal_task_completed") is True):
        if formal:
            _apply_verified_signature(row, contract)
        if result.completed_at and result.contract_number and not details.get("contract_number"):
            contract.details = {**details, "contract_number": result.contract_number}
            contract.save(update_fields=["details", "updated_at"])
        return details["state"]

    if formal:
        task_complete = result.task_completed is not False and (
            result.raw_status == "已完成"
            or result.task_completed is True
            and result.raw_status
            not in {"任务已创建", "填写中", "签署中", "待企业审批", "审批中", "部分签署"}
        )
        if result.completed_at and (not task_complete or result.completed_at > timezone.now()):
            return "needs_review"
        if not result.completed_at and (task_complete or details.get("signed_at")):
            return "needs_review"

    if result.task_completed is False:
        next_details = {
            **details,
            "state": "needs_review",
            "provider_status": result.raw_status,
            "provider_terminal": True,
            "result_read_at": timezone.now().isoformat(),
        }
        if next_details != details:
            contract.details = next_details
            contract.save(update_fields=["details", "updated_at"])
        return "needs_review"

    state = "signed" if result.completed_at else "launched"
    if (
        formal
        and result.completed_at
        and details.get("state") == "archived"
        and details.get("pdf_path")
    ):
        state = "archived"
    next_details = {
        **details,
        "state": state,
        "provider_status": result.raw_status,
        **({"formal_task_completed": True} if formal and result.completed_at else {}),
        "signed_at": result.completed_at.isoformat() if result.completed_at else None,
        "contract_number": result.contract_number,
    }
    if details != next_details:
        contract.details = {**next_details, "result_read_at": timezone.now().isoformat()}
        contract.save(update_fields=["details", "updated_at"])
    if result.completed_at:
        _apply_verified_signature(row, contract)
    return state


@transaction.atomic
def _archive(contract_id, onboarding_id, pdf):
    row = _lock_current_onboarding(onboarding_id)
    if row is None or row.details.get("direct_contract_id") != contract_id:
        return "stopped"
    contract = EmploymentContract.objects.select_for_update().filter(pk=contract_id).first()
    if not _matches_onboarding_contract(contract, row):
        return "needs_review"
    if contract.details["state"] != "signed":
        return contract.details["state"]
    issue = "file_missing" if not pdf else ""
    path = ""
    if pdf:
        if integration_services.validate_direct_contract_pdf(pdf):
            digest = sha256(pdf).hexdigest()
            path = f"hr/direct-contracts/{contract.pk}/{digest}.pdf"
            try:
                if not default_storage.exists(path):
                    path = default_storage.save(path, ContentFile(pdf))
            except OSError:
                issue = "storage_failed"
                path = ""
        else:
            issue = "invalid_pdf"

    if issue:
        logger.warning(
            "onboarding_contract onboarding_id=%s contract_id=%s step=archive issue=%s",
            onboarding_id,
            contract_id,
            issue,
        )
    details = {**contract.details, "archive_issue": issue}
    if path:
        details.update(state="archived", pdf_path=path)
    if details != contract.details:
        contract.details = details
        contract.save(update_fields=["details", "updated_at"])
    return details["state"]


def process_direct_onboarding_contract(onboarding_id, *, followup_only=False):
    provider = integration_services.get_direct_contract_provider()
    if provider is None:
        return "unconfigured"
    preparation = None
    if not followup_only:
        contract_id = (
            PendingOnboarding.objects.filter(pk=onboarding_id)
            .values_list("details__direct_contract_id", flat=True)
            .first()
        )
        if (
            contract_id is None
            or EmploymentContract.objects.filter(
                pk=contract_id, details__source=SOURCE, details__state=RETRY_READY
            ).exists()
        ):
            preparation = provider.prepare(onboarding_id)
    state, contract_id, details = _claim(onboarding_id, preparation)
    if state == "claimed":
        payload = deepcopy(preparation.template_payload)
        payload["autoStart"] = True
        # FASC v5.1 receives the MMOS business reference at the request root.
        payload["transReferenceId"] = details["reference"]
        try:
            task_id = _contract_step(onboarding_id, contract_id, "launch", provider.launch, payload)
        except Exception:
            # The request may have reached the vendor. A later worker must not send it again.
            _record_launch(contract_id, details["reference"], None)
            logger.warning(
                "onboarding_contract onboarding_id=%s contract_id=%s result=launch_needs_review",
                onboarding_id,
                contract_id,
            )
            raise RuntimeError("Direct contract launch requires reconciliation") from None
        _record_launch(contract_id, details["reference"], task_id)
        return "launched" if task_id else "needs_review"
    if state == "archived" and details.get("contract_number"):
        return state
    if state in {"launched", "signed", "archived"}:
        result = _contract_step(
            onboarding_id, contract_id, "read_result", provider.read_result, details["task_id"]
        )
        state = _record_result(contract_id, onboarding_id, result)
        logger.info(
            "onboarding_contract onboarding_id=%s contract_id=%s step=apply_result state=%s",
            onboarding_id,
            contract_id,
            state,
        )
    if state == "signed":
        pdf = _contract_step(
            onboarding_id, contract_id, "read_pdf", provider.read_signed_pdf, details["task_id"]
        )
        return _contract_step(
            onboarding_id, contract_id, "archive", _archive, contract_id, onboarding_id, pdf
        )
    return "needs_review" if state == "launch_pending" else state
