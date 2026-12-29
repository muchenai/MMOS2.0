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
from modules.integration.types import (
    DirectContractNonCreationEvidence,
    DirectContractResult,
)

from ..models import EmploymentContract, OnboardingSigningReceipt, PendingOnboarding, Person
from ..onboarding_policy import ContractLaunchDecision, decide_contract_launch
from .candidate_sample_supplement import lock_local_candidate_updates
from .contract_exit import apply_late_signature_exit, contract_type_for_person
from .onboarding_access import permits_contract_action, permits_onboarding_action

SOURCE = "fadada_direct"
WORD_PDF_SOURCE = "fadada_word_pdf"
WORD_PDF_RENDER_MODES = ("word_pdf", "external_claimed")
WORD_PDF_TERMINAL_UNSIGNED_STATES = frozenset(
    {"failed", "terminated", "cancelled", "revoked", "expired", "abolished"}
)
FOLLOWUP_INTERVAL = timedelta(minutes=5)
FOLLOWUP_BATCH_SIZE = 100
UNCERTAIN_STATES = frozenset({"launch_pending", "needs_review"})
RETRY_READY = "retry_ready"
# Marks a retry that is allowed without vendor proof of non-creation, because the
# previous task is known to have ended without a signature.
TERMINAL_RETRY = "terminal_retry"
LEGACY_ABOLISHING_RETRY = Q(details__contains={TERMINAL_RETRY: {"provider_status": "abolishing"}})
TERMINAL_REASONS = {
    "task_terminated": "法大大签署任务已被撤销或终止",
    "expired": "法大大签署任务已过期",
    "revoked": "法大大签署任务已被撤回",
}
# Outcome keys that belong to one attempt; a new attempt must not inherit them.
ATTEMPT_KEYS = (
    "provider_status",
    "provider_terminal",
    "result_read_at",
    "signed_at",
    "contract_number",
    "pdf_path",
    "archive_issue",
    "retry_blocked_reason",
    "formal_task_completed",
)
logger = logging.getLogger("modules.hr.onboarding")


def may_retry_terminal_task(details):
    return (
        details.get("state") == "needs_review"
        and details.get("provider_terminal") is True
        and details.get("provider_status") in TERMINAL_REASONS
        and bool(details.get("task_id"))
    )


def _word_pdf_active_or_signed_filter() -> Q:
    return (Q(details__source=WORD_PDF_SOURCE) | Q(render_mode__in=WORD_PDF_RENDER_MODES)) & (
        ~Q(details__state__in=WORD_PDF_TERMINAL_UNSIGNED_STATES) | Q(details__signed_at__gt="")
    )


def _has_active_or_signed_word_pdf_onboarding_contract(onboarding_id: int) -> bool:
    return (
        EmploymentContract.objects.annotate(
            case_ref=KeyTextTransform("onboarding_id", "details"),
        )
        .filter(
            _word_pdf_active_or_signed_filter(),
            status="ACTIVE",
            case_ref=str(onboarding_id),
        )
        .exists()
    )


def _queue_pending_direct_launches(now):
    from ..services import request_direct_onboarding_contract

    # 2.18.0 v1.1 §9.4：word_pdf 模式下禁止新建旧模板入职直签发起，在途老任务照常轮询归档。
    if getattr(settings, "CONTRACT_SIGNING_MODE", "hybrid") == "word_pdf":
        return 0

    later_case = PendingOnboarding.objects.filter(
        person_id=OuterRef("person_id"), status="ACTIVE", pk__gt=OuterRef("pk")
    )
    active_word_pdf = EmploymentContract.objects.annotate(
        case_ref=KeyTextTransform("onboarding_id", "details"),
    ).filter(
        _word_pdf_active_or_signed_filter(),
        status="ACTIVE",
        case_ref=Cast(OuterRef("pk"), CharField()),
    )
    approved_retry = EmploymentContract.objects.annotate(
        case_ref=KeyTextTransform("onboarding_id", "details"),
        person_ref=KeyTextTransform("person_id", "details"),
        contract_ref=Cast("pk", CharField()),
    ).filter(
        ~LEGACY_ABOLISHING_RETRY,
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
        .filter(~Exists(active_word_pdf))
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
    from ..services import (
        queue_auto_dispatch_word_pdf_contracts,
        queue_word_pdf_contract_followups,
        request_direct_onboarding_contract,
    )

    word_pdf_queued = queue_word_pdf_contract_followups() + queue_auto_dispatch_word_pdf_contracts()
    if not settings.FADADA_ONBOARDING_PROVIDER_FACTORY:
        return word_pdf_queued
    # The flag is advisory: a broken factory path must not take the polling task
    # down, so an unusable provider falls back to the widest sweep scope.
    try:
        provider = integration_services.get_direct_contract_provider()
    except Exception:
        logger.warning("onboarding_contract step=provider_lookup result=failed", exc_info=True)
        provider = None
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
        )
        .filter(
            Q(
                person__status="ACTIVE",
                person__employment_status__in=(
                    Person.EmploymentStatus.PENDING_ONBOARDING,
                    Person.EmploymentStatus.EMPLOYED,
                    Person.EmploymentStatus.LEAVING,
                    Person.EmploymentStatus.LEFT,
                ),
            )
            | Q(
                person__status="INACTIVE",
                person__employment_status=Person.EmploymentStatus.LEFT,
            )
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
    active_task = Q(details__has_key="task_id") & ~Q(details__task_id__in=[None, ""])
    pending = (
        Q(details__state__in=["launched", "signed"])
        | archived_needs_followup
        | Q(details__state="needs_review", details__provider_status="abolishing")
    )
    legacy_retry = Q(details__state=RETRY_READY) & LEGACY_ABOLISHING_RETRY
    contracts = list(
        EmploymentContract.objects.filter(status="ACTIVE", details__source=SOURCE)
        .annotate(
            case_key=KeyTextTransform("onboarding_id", "details"),
            contract_key=Cast("pk", CharField()),
        )
        .filter((active_task & pending) | legacy_retry)
        .filter(Exists(current_onboardings))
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
    return word_pdf_queued + len(contracts) + _queue_pending_direct_launches(now)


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
    # 已建档后的离职中／已离职人员仍要接收迟到签署结果并归档，
    # 但不据此把人员刷回在职（2.8.0 合同结果与状态、2.10.0 §4.7 迟到处理）。
    resumable_status = {
        Person.EmploymentStatus.EMPLOYED,
        Person.EmploymentStatus.LEAVING,
        Person.EmploymentStatus.LEFT,
    }
    has_direct_contract = bool(row.details.get("direct_contract_id"))
    status_ok = person.status == "ACTIVE" or (
        person.status == "INACTIVE"
        and person.employment_status == Person.EmploymentStatus.LEFT
        and has_direct_contract
    )
    if (
        not status_ok
        or (
            person.employment_status != Person.EmploymentStatus.PENDING_ONBOARDING
            and not (person.employment_status in resumable_status and has_direct_contract)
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


def _reset_contract_failure(row):
    row.details = {**row.details, "direct_contract_status": "waiting"}
    for key in (
        "direct_contract_failure_reason",
        "direct_contract_failed_at",
        "direct_contract_provider_status",
    ):
        row.details.pop(key, None)


def _restore_abolishing_task(row, contract):
    """旧版将作废中标为失败，甚至已批准重发。恢复原任务后只能继续回查。"""
    details = contract.details
    retry = details.get(TERMINAL_RETRY) or {}
    if details["state"] == RETRY_READY and retry.get("provider_status") == "abolishing":
        if retry.get("reference") != details.get("reference") or not retry.get("task_id"):
            return "needs_review"
        details["task_id"] = retry["task_id"]
        details.pop(TERMINAL_RETRY)
    elif not (
        details["state"] == "needs_review"
        and details.get("provider_status") == "abolishing"
        and details.get("task_id")
    ):
        return None
    details.update(state="launched", provider_status="abolishing")
    details.pop("provider_terminal", None)
    contract.save(update_fields=["details", "updated_at"])
    if row.details.get("direct_contract_status") == "failed":
        _reset_contract_failure(row)
        row.save(update_fields=["details", "updated_at"])
    return "launched"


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
        restored = _restore_abolishing_task(row, contract)
        if restored:
            return restored, contract.pk, contract.details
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
        if row.person.status != "ACTIVE" or row.person.employment_status in {
            Person.EmploymentStatus.LEAVING,
            Person.EmploymentStatus.LEFT,
        }:
            # 已离职不再重新发起签署；保留原台账与原因，交人工决定是否续办。
            return "stopped", contract.pk, contract.details
        terminal_retry = contract.details.get(TERMINAL_RETRY) or {}
        attempt_authorized = (
            terminal_retry.get("reference") == contract.details.get("reference")
            and terminal_retry.get("provider_status") in TERMINAL_REASONS
        )
        if contract.details.get("task_id") or not (
            attempt_authorized
            or any(
                item["reference"] == contract.details.get("reference")
                for item in _retry_confirmations(contract)
            )
        ):
            return "needs_review", contract.pk, contract.details

    if getattr(
        settings, "CONTRACT_SIGNING_MODE", "hybrid"
    ) == "word_pdf" or _has_active_or_signed_word_pdf_onboarding_contract(row.pk):
        return "stopped", contract.pk if contract else None, contract.details if contract else None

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
        next_row_details = dict(row.details)
        if contract is not None and decision == ContractLaunchDecision.RECONCILE:
            contract.details = {
                **contract.details,
                "state": "needs_review",
                "retry_blocked_reason": "existing_task",
            }
            contract.save(update_fields=["details", "updated_at"])
        elif preparation.block_reason:
            next_row_details["contract_block_reason"] = preparation.block_reason
            if preparation.contract_type:
                next_row_details["contract_missing_type"] = preparation.contract_type
            else:
                next_row_details.pop("contract_missing_type", None)
            next_row_details.pop("contract_missing_fields", None)
        elif preparation.missing_fields:
            next_row_details["contract_missing_fields"] = [
                dict(item) for item in preparation.missing_fields
            ]
            next_row_details.pop("contract_block_reason", None)
            next_row_details.pop("contract_missing_type", None)
        if next_row_details != row.details:
            row.details = next_row_details
            row.save(update_fields=["details", "updated_at"])
        return (
            ("needs_review" if decision == ContractLaunchDecision.RECONCILE else "waiting"),
            None,
            None,
        )

    if not preparation.template_payload.get("signTemplateId"):
        return "waiting", None, None
    contract_type = preparation.contract_type or contract_type_for_person(row.person)
    employment_type_snapshot = (getattr(row.person, "employment_type", "") or "").strip()
    sign_template_id = str(preparation.template_payload.get("signTemplateId") or "").strip()
    details = {
        **(contract.details if contract else {}),
        "source": SOURCE,
        "onboarding_id": row.pk,
        "person_id": row.person_id,
        # 入职办理只发起一份合同，办理关联即主合同依据；类型按用工类型映射，未知留空。
        "contract_category": "MAIN",
        "contract_type": contract_type,
        "employment_type_snapshot": employment_type_snapshot,
        "sign_template_id": sign_template_id,
        "reference": uuid4().hex,
        "state": "launch_pending",
        "launch_claimed_at": timezone.now().isoformat(),
    }
    # The authorization to retry belongs to the previous attempt only.
    details.pop(TERMINAL_RETRY, None)
    if contract is None:
        contract = EmploymentContract.objects.create(details=details)
        next_row_details = {**row.details, "direct_contract_id": contract.pk}
        for key in ("contract_missing_fields", "contract_block_reason", "contract_missing_type"):
            next_row_details.pop(key, None)
        row.details = next_row_details
        row.save(update_fields=["details", "updated_at"])
    else:
        contract.details = details
        contract.save(update_fields=["details", "updated_at"])
        clear_keys = ("contract_missing_fields", "contract_block_reason", "contract_missing_type")
        if any(key in row.details for key in clear_keys):
            next_row_details = dict(row.details)
            for key in clear_keys:
                next_row_details.pop(key, None)
            row.details = next_row_details
            row.save(update_fields=["details", "updated_at"])
    record_business_operation(
        actor=None,
        action="employment_contract.direct_launch_claimed",
        object_type="employment_contract",
        object_id=contract.pk,
        after={
            "onboarding_id": row.pk,
            "person_id": row.person_id,
            "contract_type": contract_type,
            "employment_type_snapshot": employment_type_snapshot,
            "sign_template_id": sign_template_id,
        },
    )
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
        or EmploymentContract.objects.filter(status="ACTIVE", details__task_id=task_id)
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
        or row.person.status != "ACTIVE"
        or row.person.employment_status
        in {Person.EmploymentStatus.LEAVING, Person.EmploymentStatus.LEFT}
        or row.details.get("direct_contract_id") != contract_id
        or not _matches_onboarding_contract(contract, row)
    ):
        raise HttpError(409, "本次入职办理已变化，请刷新后核对")

    if _has_active_or_signed_word_pdf_onboarding_contract(row.pk):
        raise HttpError(409, "该入职单已通过新版合同流程发起或完成签署，不能重复发起旧模板签署")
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


def retry_terminal_direct_contract(actor, onboarding_id, *, reason):
    """Re-issue a contract whose vendor task ended without a signature.

    Only a terminal outcome (rejected, withdrawn, expired) qualifies. An unknown or
    in-flight launch still has to go through reconciliation first, otherwise HR would
    open a second live signing task for the same person.
    """
    from .local_onboarding_account import _visible_local_onboarding

    if not permits_direct_recovery(actor):
        raise PermissionDenied
    reason = reason.strip()
    if not reason:
        raise HttpError(422, "请填写重新发起的原因")
    visible, _ = _visible_local_onboarding(actor, write=True)
    if not visible.filter(pk=onboarding_id).exists():
        raise HttpError(404, "未找到可办理的入职记录")
    return _schedule_terminal_retry(actor, onboarding_id, reason)


@transaction.atomic
def _schedule_terminal_retry(actor, onboarding_id, reason):
    from ..services import request_direct_onboarding_contract

    row = _lock_current_onboarding(onboarding_id)
    if (
        row is None
        or row.person.status != "ACTIVE"
        or row.person.employment_status
        in {Person.EmploymentStatus.LEAVING, Person.EmploymentStatus.LEFT}
    ):
        raise HttpError(409, "本次入职办理已变化，请刷新后核对")
    contract = (
        EmploymentContract.objects.select_for_update()
        .filter(pk=row.details.get("direct_contract_id"))
        .first()
    )
    if not _matches_onboarding_contract(contract, row):
        raise HttpError(409, "未找到本次发起记录")
    if _has_active_or_signed_word_pdf_onboarding_contract(row.pk):
        raise HttpError(409, "该入职单已通过新版合同流程发起或完成签署，不能重复发起旧模板签署")
    details = contract.details
    reference = details.get("reference")
    if details.get("state") == RETRY_READY:
        retry = details.get(TERMINAL_RETRY) or {}
        if retry.get("reference") == reference and retry.get("provider_status") in TERMINAL_REASONS:
            return True
        raise HttpError(409, "本次办理已在重新发起流程中，请刷新后核对")
    if not may_retry_terminal_task(details):
        raise HttpError(409, "只有法大大已明确终止的合同才能重新发起")
    if row.details.get("direct_contract_status") != "failed":
        raise HttpError(409, "入职单尚未记录签署失败，请刷新后核对")

    now = timezone.now()
    previous_task_id = details.get("task_id")
    receipt = (
        OnboardingSigningReceipt.objects.select_for_update()
        .filter(onboarding=row, superseded_at__isnull=True)
        .first()
    )
    if receipt:
        if receipt.task_id != previous_task_id or receipt.state != "unsigned" or receipt.applied_at:
            raise HttpError(409, "签署表与终止任务不一致，请先核对")
        receipt.superseded_at = now
        receipt.save(update_fields=["superseded_at"])
    next_details = {key: value for key, value in details.items() if key not in ATTEMPT_KEYS}
    next_details.update(
        state=RETRY_READY,
        task_id="",
        retry_requested_at=now.isoformat(),
    )
    next_details[TERMINAL_RETRY] = {
        "reference": reference,
        "task_id": previous_task_id,
        "provider_status": details.get("provider_status"),
        "reason": reason,
        "requested_at": now.isoformat(),
        "requested_by": getattr(actor, "pk", None),
    }
    contract.details = next_details
    contract.save(update_fields=["details", "updated_at"])

    _reset_contract_failure(row)
    row.next_contract_launch_at = now
    row.save(update_fields=["details", "next_contract_launch_at", "updated_at"])

    record_business_operation(
        actor=actor,
        action="employment_contract.direct_retry_requested",
        object_type="employment_contract",
        object_id=contract.pk,
        before={"status": "failed", "provider_status": details.get("provider_status")},
        after={
            "person_id": row.person_id,
            "launch_reference": reference,
            "previous_task_id": previous_task_id,
            "superseded_receipt_id": receipt.pk if receipt else None,
            "relaunch_reason": reason,
            "requested_at": now,
        },
        reason=reason,
    )
    request_direct_onboarding_contract(onboarding_id)
    return True


def _mark_contract_failed(row, result: DirectContractResult) -> None:
    """Surface a terminal provider status on the case itself and alert HR.

    A rejected, withdrawn or expired task never produces a signature, so the
    polling sweep would otherwise keep reporting the same review state with
    nobody noticing. The case carries the reason and the anomaly queue gets one
    idempotent entry; the Feishu notice runs after commit and never blocks it.
    """
    reason = TERMINAL_REASONS.get(result.raw_status, f"法大大签署任务已终止（{result.raw_status}）")
    if row.details.get("direct_contract_failure_reason") == reason:
        return
    row.details = {
        **row.details,
        "direct_contract_status": "failed",
        "direct_contract_failure_reason": reason,
        "direct_contract_failed_at": timezone.now().isoformat(),
        "direct_contract_provider_status": result.raw_status,
    }
    row.save(update_fields=["details", "updated_at"])

    from .onboarding_anomalies import open_contract_failure_anomaly

    anomaly = open_contract_failure_anomaly(row, reason=reason)
    record_business_operation(
        actor=None,
        action="onboarding.contract_terminated",
        object_type="pending_onboarding",
        object_id=row.pk,
        after={
            "provider_status": result.raw_status,
            "reason": reason,
            "anomaly_id": anomaly.pk,
            "task_id": result.task_id,
        },
    )
    onboarding_id = row.pk
    transaction.on_commit(lambda: _notify_contract_failed(onboarding_id, reason))


def _notify_contract_failed(onboarding_id: int, reason: str) -> None:
    """Best-effort Feishu notice to the configured HR owner; never raises."""
    owner_id = getattr(settings, "HR_ONBOARDING_BUSINESS_OWNER_USER_ID", None)
    if not owner_id:
        logger.info("contract_failed_notice_skipped onboarding=%s reason=no_owner", onboarding_id)
        return
    try:
        sent = integration_services.send_hr_user_notice(
            owner_id,
            f"入职合同未完成签署：{reason}。入职单 {onboarding_id} 已转入待核对。",
            message_key=f"onboarding-contract-failed:{onboarding_id}",
        )
    except Exception:
        logger.warning("contract_failed_notice_failed onboarding=%s", onboarding_id, exc_info=True)
        return
    if not sent:
        logger.info(
            "contract_failed_notice_skipped onboarding=%s reason=no_feishu_identity",
            onboarding_id,
        )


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
    if result.completed_at and (
        result.raw_status == "abolishing" or result.task_completed is False
    ):
        return "needs_review"
    if may_retry_terminal_task(details) and result.raw_status == "abolishing":
        # 迟到的轮询结果不能把已经确认终止的任务改回处理中。
        return "needs_review"

    formal = bool(row.details.get("formal_candidate_source"))
    verified = bool(details.get("signed_at")) and (
        not formal or details.get("formal_task_completed") is True
    )
    exited = row.person.employment_status in {
        Person.EmploymentStatus.LEAVING,
        Person.EmploymentStatus.LEFT,
    }
    archive_only = verified and details["state"] in {"signed", "archived"} and exited
    if formal and not archive_only and exited and result.completed_at is not None:
        receipt = row.signing_receipt
        same_verified_receipt = bool(
            receipt is not None
            and receipt.state == "signed"
            and receipt.applied_at is not None
            and receipt.superseded_at is None
            and receipt.task_id == result.task_id
        )
        if same_verified_receipt:
            from zoneinfo import ZoneInfo

            from ..models import Resignation

            completed_day = timezone.localtime(
                result.completed_at, ZoneInfo("Asia/Shanghai")
            ).date()
            latest_exit = (
                Resignation.objects.filter(person_id=row.person_id, status="APPLIED")
                .order_by("-last_working_date", "-pk")
                .first()
            )
            if (
                latest_exit is None
                or latest_exit.last_working_date is None
                or completed_day <= latest_exit.last_working_date
            ):
                archive_only = True
    if formal:
        from .formal_onboarding_signing import eligible_direct_result

        if not eligible_direct_result(row, result.task_id, archive_only=archive_only):
            return "needs_review"
    if verified:
        if formal and not archive_only:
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

    if result.task_completed is False and result.raw_status in TERMINAL_REASONS:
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
        _mark_contract_failed(row, result)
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
        if not archive_only:
            _apply_verified_signature(row, contract)
        # 2.10.0 §4.7：签署结果迟到时（含离职后补档与同档复聘），按对应任职离职生效日结束合同执行。
        apply_late_signature_exit(
            contract,
            person_id=row.person_id,
            reason="离职生效后收到迟到签署结果，按对应任职离职生效日结束合同执行",
        )
    return state


@transaction.atomic
def _archive(contract_id, onboarding_id, result, pdf):
    row = _lock_current_onboarding(onboarding_id)
    if row is None or row.details.get("direct_contract_id") != contract_id:
        return "stopped"
    contract = EmploymentContract.objects.select_for_update().filter(pk=contract_id).first()
    if (
        not _matches_onboarding_contract(contract, row)
        or contract.details.get("task_id") != result.task_id
        or contract.details.get("reference") != result.reference
        or row.person_id != result.person_id
    ):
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
            except integration_services.STORAGE_IO_ERRORS:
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
    if (
        not followup_only
        and getattr(settings, "CONTRACT_SIGNING_MODE", "hybrid") != "word_pdf"
        and not _has_active_or_signed_word_pdf_onboarding_contract(onboarding_id)
    ):
        contract_id = (
            PendingOnboarding.objects.filter(pk=onboarding_id)
            .values_list("details__direct_contract_id", flat=True)
            .first()
        )
        if (
            contract_id is None
            or EmploymentContract.objects.filter(
                ~LEGACY_ABOLISHING_RETRY,
                pk=contract_id,
                details__source=SOURCE,
                details__state=RETRY_READY,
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
            onboarding_id, contract_id, "archive", _archive, contract_id, onboarding_id, result, pdf
        )
    return "needs_review" if state == "launch_pending" else state
