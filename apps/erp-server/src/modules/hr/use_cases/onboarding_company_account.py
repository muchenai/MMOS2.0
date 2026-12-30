"""Provision only the enterprise account belonging to this formal, training-passed case."""

import re
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.integration import services as integration

from ..material_intake_form import effective_material_fields
from ..models import (
    Candidate,
    CandidateNumberReservation,
    OnboardingAccountRequest,
    OnboardingMaterialIntake,
    OnboardingMaterialReceipt,
    PendingOnboarding,
)
from .candidate_sample_supplement import lock_local_candidate_updates
from .candidate_training import _within_training_scope, recruitment_number_verified
from .formal_candidate_intake import formal_training_scope_confirmed
from .local_onboarding_account import (
    _preparation_facts,
    _preparation_open,
    _visible_local_onboarding,
)
from .onboarding_access import (
    _permits_configured_action,
    authorize_onboarding_action,
    onboarding_case_scope,
)
from .onboarding_feishu_activation import bind_onboarding_feishu_account

State = OnboardingAccountRequest.State
PERMISSION = "hr.provision_onboarding_accounts"
LEASE_TIME = timedelta(minutes=5)
ISSUES = {
    "case_stopped": "本次入职已停止或培训结果已变化。",
    "identity_conflict": "候选人、工号或企业账号的归属待核对。",
    "directory_config": "人事应用、租户或正式候选来源需要核对。",
    "directory_read": "未取得完整的企业账号查询结果。",
    "directory_write_disabled": "本租户的人事应用尚未启用通讯录写入。",
    "department_unmapped": "请核对本次任职部门及其飞书部门映射。",
    "contact_missing": "请核对已关联入职资料中的本人联系电话。",
    "activation_unknown": "现有账号的身份或激活状态尚待飞书核实。",
    "original_unknown": "原请求结果尚未查明，请再次核对原请求。",
    "create_conflict": "飞书报告工号、账号或手机号已被占用，请核对原账号。",
    "create_auth_failed": "取得人事应用凭证失败，创建请求尚未发出。",
    "create_rejected": "飞书明确拒绝本次创建，请核对申请参数和授权后重试。",
    "creation_disabled": "企业账号创建尚未启用。",
    "permission_changed": "办理人的权限或数据范围已变化。",
}


class AccountReview(Exception):
    pass


def can_request_account(actor):
    return _permits_configured_action(actor, PERMISSION)


def account_request_view(action):
    return {
        "state": action.state,
        "reason": ISSUES.get(action.issue),
        "reference": str(action.reference),
    }


def _audit(action, event):
    record_business_operation(
        actor=action.requested_by,
        action=event,
        object_type="onboarding_account_request",
        object_id=action.pk,
        after={"onboarding_id": action.onboarding_id, "state": action.state, "issue": action.issue},
    )


def _publish(pk):
    from ..tasks import process_onboarding_account_task

    transaction.on_commit(lambda: process_onboarding_account_task.delay(pk), robust=True)


def ensure_account_request(row, actor=None):
    job, created = OnboardingAccountRequest.objects.get_or_create(
        onboarding=row, defaults={"requested_by": actor}
    )
    if created:
        _audit(job, "onboarding.account_requested")
        _publish(job.pk)
    return job


@transaction.atomic
def request_onboarding_company_account(actor, onboarding_id):
    if not settings.HR_ONBOARDING_ENABLED or not settings.FEISHU_ONBOARDING_ACTIVATION_ENABLED:
        raise HttpError(404, "正式企业账号办理尚未启用")
    authorize_onboarding_action(actor, "hr.change_pendingonboarding")
    if not can_request_account(actor):
        raise PermissionDenied
    lock_local_candidate_updates()
    rows, candidates = _visible_local_onboarding(actor, write=True)
    row = rows.select_for_update(of=("self",)).filter(pk=onboarding_id).first()
    if not row or not row.details.get("formal_candidate_source"):
        raise HttpError(404, "未找到本次正式入职办理")
    bound = row.details.get("feishu_account")
    if (
        row.status != "ACTIVE"
        or row.details.get("local_exit")
        or row.details.get("training_terminated_at")
    ):
        raise HttpError(409, ISSUES["case_stopped"])
    if not bound and not _preparation_open(row, candidates[row.training_candidate]):
        raise HttpError(409, ISSUES["case_stopped"])
    prior = getattr(row, "account_request", None)
    if (
        not bound
        and not settings.FEISHU_ONBOARDING_ACCOUNT_CREATION_ENABLED
        and not (prior and prior.sent_at)
    ):
        raise HttpError(409, ISSUES["creation_disabled"])
    job = ensure_account_request(row, actor)
    if job.state == State.BOUND and bound:
        from .onboarding_feishu_activation import _enqueue

        _enqueue(row.pk)
    elif job.state in (State.REVIEW, State.UNKNOWN):
        job.requested_by = actor
        job.state = State.QUEUED
        if job.issue != "create_conflict":
            job.issue = ""
        job.next_check_at = timezone.now()
        job.save(update_fields=["requested_by", "state", "issue", "next_check_at", "updated_at"])
        _audit(job, "onboarding.account_requested")
        _publish(job.pk)
    return account_request_view(job)


def recover_onboarding_account_requests():
    now = timezone.now()
    due = (
        OnboardingAccountRequest.objects.filter(
            state__in=(State.QUEUED, State.CHECKING), next_check_at__lte=now
        )
        .order_by("next_check_at", "pk")
        .values_list("pk", flat=True)[:50]
    )
    ids = list(due)
    for pk in ids:
        _publish(pk)
    return len(ids)


@transaction.atomic
def _claim(pk):
    job = OnboardingAccountRequest.objects.select_for_update().filter(pk=pk).first()
    if not job or job.state not in (State.QUEUED, State.CHECKING):
        return None
    now = timezone.now()
    if job.state == State.CHECKING and job.next_check_at and job.next_check_at > now:
        return None
    job.state, job.lease, job.next_check_at = State.CHECKING, uuid.uuid4(), now + LEASE_TIME
    job.save(update_fields=["state", "lease", "next_check_at", "updated_at"])
    return job


def _case_facts(job):
    row = PendingOnboarding.objects.get(pk=job.onboarding_id)
    candidate = (
        Candidate.objects.select_related("formal_source", "training_project")
        .filter(
            pk=row.details.get("local_training_candidate_id"),
            source_key=row.details.get("formal_candidate_source"),
            status="ACTIVE",
        )
        .first()
    )
    if not candidate or not hasattr(candidate, "formal_source"):
        raise AccountReview("identity_conflict")
    if (
        row.status != "ACTIVE"
        or row.details.get("local_exit")
        or row.details.get("training_terminated_at")
        or _preparation_facts(row)["hiring_intent"] == "DECLINED"
        or not row.details.get("feishu_account")
        and not _preparation_open(row, candidate.details)
    ):
        raise AccountReview("case_stopped")
    if job.requested_by_id:
        actor = job.requested_by
        try:
            authorize_onboarding_action(actor, "hr.view_pendingonboarding")
            authorize_onboarding_action(actor, "hr.change_pendingonboarding")
            if not can_request_account(actor) or not _within_training_scope(
                actor, candidate, onboarding_case_scope(actor), write=True
            ):
                raise PermissionDenied
            if (
                row.person_id
                and not _visible_local_onboarding(actor, write=True)[0].filter(pk=row.pk).exists()
            ):
                raise PermissionDenied
        except (PermissionDenied, HttpError):
            raise AccountReview("permission_changed") from None
    source = candidate.formal_source
    number = row.details.get("employee_no")
    reservation = CandidateNumberReservation.objects.filter(
        employee_no=number, source_key=candidate.source_key, ownership_review={}
    ).first()
    if (
        not number
        or not reservation
        or candidate.details.get("employee_no") != number
        or row.person_id
        and reservation.person_id != row.person_id
        or source.issues
        or source.read_issue
        or not formal_training_scope_confirmed(candidate)
        or not recruitment_number_verified(candidate)
        or not row.details.get("recruitment_number")
        or candidate.details.get("recruitment_number") != row.details["recruitment_number"]
    ):
        raise AccountReview("identity_conflict")
    try:
        app_id, tenant_key = integration.onboarding_provisioning_directory(source.source)
    except integration.FeishuError:
        raise AccountReview("directory_config") from None
    identity = {"app_id": app_id, "tenant_key": tenant_key, "employee_no": number}
    if job.tenant_key and any(getattr(job, key) != value for key, value in identity.items()):
        raise AccountReview("identity_conflict")
    return row, candidate, reservation, identity


@sensitive_variables()
def _create_fields(row, candidate):
    department = _preparation_facts(row)["department_id"]
    if not department:
        raise AccountReview("department_unmapped")
    intakes = list(
        OnboardingMaterialIntake.objects.select_related("receipt", "offer_source").filter(
            receipt__onboarding=row,
            submitted_at__isnull=False,
        )[:2]
    )
    if len(intakes) != 1:
        raise AccountReview("contact_missing")
    intake = intakes[0]
    receipt = intake.receipt
    if (
        receipt.match_status != OnboardingMaterialReceipt.MatchStatus.MATCHED
        or receipt.match_issue
        or receipt.candidate_id != candidate.pk
        or receipt.bound_person_id is not None
        or intake.candidate_id not in (None, candidate.pk)
        or intake.offer_source_id
        and not intake.offer_source.is_active
        or receipt.recruitment_number != row.details["recruitment_number"]
        or intake.recruitment_number != receipt.recruitment_number
    ):
        raise AccountReview("identity_conflict")
    phone = effective_material_fields(intake).get("phone")
    if not phone or not re.fullmatch(r"(?:1[3-9][0-9]{9}|\+[1-9][0-9]{6,14})", phone):
        raise AccountReview("contact_missing")
    name = candidate.formal_source.snapshot.get("name")
    if not isinstance(name, str) or not name.strip():
        raise AccountReview("identity_conflict")
    personnel_type = candidate.formal_source.snapshot.get("personnel_type")
    return name.strip(), phone, department, personnel_type


@transaction.atomic
@sensitive_variables()
def _reserve_send(job, identity):
    lock_local_candidate_updates()
    current = OnboardingAccountRequest.objects.select_for_update().get(pk=job.pk)
    if current.lease != job.lease or current.sent_at is not None:
        return None
    row, candidate, reservation, updated = _case_facts(current)
    if updated != identity or row.details.get("feishu_account") or reservation.person_id:
        raise AccountReview("identity_conflict")
    if not settings.FEISHU_ONBOARDING_ACCOUNT_CREATION_ENABLED:
        raise AccountReview("creation_disabled")
    name, phone, department, personnel_type = _create_fields(row, candidate)
    external = integration.onboarding_provisioning_department(
        identity["app_id"], identity["tenant_key"], department
    )
    current.app_id, current.tenant_key, current.employee_no = (
        identity["app_id"],
        identity["tenant_key"],
        identity["employee_no"],
    )
    current.sent_at = timezone.now()
    current.save(update_fields=["app_id", "tenant_key", "employee_no", "sent_at", "updated_at"])
    return {
        "reference": current.reference,
        "name": name,
        "phone": phone,
        "department_id": external,
        "employee_type": personnel_type,
    }


@transaction.atomic
def _save_create_receipt(job, identity, open_id, created_at):
    # The response remains evidence even if training, permissions or the worker lease
    # changed while Feishu was processing the request. It never reopens a stopped case.
    from .training_account_exit import observe_late_account_receipt

    lock_local_candidate_updates()
    current = OnboardingAccountRequest.objects.select_for_update().get(pk=job.pk)
    if not current.sent_at or any(
        getattr(current, key) != value for key, value in identity.items()
    ):
        raise AccountReview("identity_conflict")
    if current.receipt_open_id and current.receipt_open_id != open_id:
        raise AccountReview("identity_conflict")
    current.receipt_open_id = open_id
    current.receipt_created_at = current.receipt_created_at or created_at
    current.save(update_fields=["receipt_open_id", "receipt_created_at", "updated_at"])
    if PendingOnboarding.objects.filter(
        Q(details__has_key="training_terminated_at") | Q(details__has_key="local_exit"),
        pk=current.onboarding_id,
        status="TERMINATED",
    ).exists():
        observe_late_account_receipt(current)
        return
    if current.lease != job.lease and current.state != State.CHECKING:
        current.state, current.next_check_at = State.QUEUED, timezone.now()
        current.save(update_fields=["state", "next_check_at", "updated_at"])
        _publish(current.pk)


@transaction.atomic
def _finish(
    job, *, issue="", identity=None, open_id="", origin="", created_at=None, rejected=False
):
    lock_local_candidate_updates()
    current = OnboardingAccountRequest.objects.select_for_update().get(pk=job.pk)
    if current.lease != job.lease:
        return "skipped"
    if open_id:
        row, _, _, checked = _case_facts(current)
        if checked != identity:
            raise AccountReview("identity_conflict")
        binding = row.details.get("feishu_account") or {}
        if binding and any(
            binding.get(k) != v for k, v in {**identity, "open_id": open_id}.items()
        ):
            raise AccountReview("identity_conflict")
        if (
            PendingOnboarding.objects.exclude(pk=row.pk)
            .filter(
                details__feishu_account__app_id=identity["app_id"],
                details__feishu_account__tenant_key=identity["tenant_key"],
                details__feishu_account__open_id=open_id,
                status="ACTIVE",
            )
            .exists()
        ):
            raise AccountReview("identity_conflict")
        if current.receipt_open_id:
            if current.receipt_open_id != open_id:
                raise AccountReview("identity_conflict")
            origin, created_at = "create_receipt", current.receipt_created_at
        bind_onboarding_feishu_account(
            row.pk,
            tenant_key=identity["tenant_key"],
            employee_no=identity["employee_no"],
            open_id=open_id,
            created_at=created_at,
            evidence_source=origin,
        )
        current.app_id, current.tenant_key, current.employee_no = (
            identity["app_id"],
            identity["tenant_key"],
            identity["employee_no"],
        )
        current.open_id = open_id
        current.state = State.BOUND
    else:
        if rejected:
            current.sent_at = None
        elif current.sent_at and current.issue == "create_conflict":
            # A later inconclusive lookup does not erase the provider's definite rejection.
            issue = "create_conflict"
        current.state = State.UNKNOWN if current.sent_at is not None else State.REVIEW
    current.issue, current.lease, current.next_check_at = issue, None, None
    current.save()
    _audit(current, "onboarding.account_result")
    return str(current.state)


@sensitive_variables()
def process_onboarding_account(pk):
    if not settings.HR_ONBOARDING_ENABLED or not settings.FEISHU_ONBOARDING_ACTIVATION_ENABLED:
        return "disabled"
    job = _claim(pk)
    if not job:
        return "skipped"
    sending = False
    try:
        row, _, _, identity = _case_facts(job)
        binding = row.details.get("feishu_account")
        if job.receipt_open_id:
            return _finish(
                job,
                identity=identity,
                open_id=job.receipt_open_id,
                origin="create_receipt",
                created_at=job.receipt_created_at,
            )
        if binding:
            if any(binding.get(k) != v for k, v in identity.items()) or not binding.get("open_id"):
                raise AccountReview("identity_conflict")
            return _finish(
                job, identity=identity, open_id=binding["open_id"], origin="existing_binding"
            )
        # A duplicate rejection is conclusive. Recheck the reserved MCE without sending again.
        # An ambiguous response can be recovered only by the original provider request identity.
        original = job.sent_at is not None and job.issue != "create_conflict"
        open_id = integration.find_onboarding_company_account(
            **identity, expected_user_id=("mmos" + job.reference.hex) if original else None
        )
        if open_id:
            if (
                integration.read_onboarding_account_activation(**identity, open_id=open_id)
                == "review"
            ):
                raise AccountReview("activation_unknown")
            return _finish(
                job,
                identity=identity,
                open_id=open_id,
                origin="original_request" if original else "directory_match",
            )
        if job.sent_at:
            raise AccountReview("original_unknown" if original else "create_conflict")
        payload = _reserve_send(job, identity)
        if payload is None:
            return "skipped"
        sending = True
        open_id, created_at = integration.create_onboarding_company_account(**identity, **payload)
        _save_create_receipt(job, identity, open_id, created_at)
        return _finish(
            job, identity=identity, open_id=open_id, origin="create_receipt", created_at=created_at
        )
    except AccountReview as exc:
        return _finish(job, issue=str(exc))
    except integration.FeishuError as exc:
        code = str(exc)
        sent = OnboardingAccountRequest.objects.filter(pk=pk, sent_at__isnull=False).exists()
        issue = code if code in ISSUES else "original_unknown" if sent else "directory_read"
        return _finish(
            job,
            issue=issue,
            rejected=sending
            and code
            in {
                "create_rejected",
                "creation_disabled",
                "directory_write_disabled",
                "create_auth_failed",
            },
        )
    except (IntegrityError, ValueError):
        return _finish(job, issue="identity_conflict")
