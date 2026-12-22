"""One signing request per renewal round, with durable unknown outcomes and PDF recovery."""

import hashlib
from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Q
from django.db.models.fields.json import KeyTextTransform
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.integration import services as integration
from modules.integration.types import DirectContractResult

from ..models import ContractRenewal, EmploymentContract, Person, RenewalSigningAttempt
from .contract_exit import apply_late_signature_exit
from .renewal_policy import (
    confirmation_source_ready,
    lock_renewal_updates,
    record_person_id,
    record_version,
    renewal_round,
    renewal_type,
)
from .renewal_signing_basis import signing_context

SOURCE = "fadada_renewal"
WORD_PDF_SOURCE = "fadada_word_pdf"
WORD_PDF_RENDER_MODES = ("word_pdf", "external_claimed")
WORD_PDF_TERMINAL_UNSIGNED_STATES = frozenset(
    {"failed", "terminated", "cancelled", "revoked", "expired", "abolished"}
)
FINAL_VENDOR_FAILURE = {"revoked", "task_terminated", "expired"}


def _has_active_or_signed_word_pdf_renewal_contract(renewal_id: int) -> bool:
    return (
        EmploymentContract.objects.annotate(
            renewal_ref=KeyTextTransform("renewal_id", "details"),
        )
        .filter(
            Q(details__source=WORD_PDF_SOURCE) | Q(render_mode__in=WORD_PDF_RENDER_MODES),
            status="ACTIVE",
            renewal_ref=str(renewal_id),
        )
        .filter(
            ~Q(details__state__in=WORD_PDF_TERMINAL_UNSIGNED_STATES) | Q(details__signed_at__gt="")
        )
        .exists()
    )


def _legacy_renewal_launch_blocked(renewal_id: int) -> bool:
    return getattr(
        settings, "CONTRACT_SIGNING_MODE", "hybrid"
    ) == "word_pdf" or _has_active_or_signed_word_pdf_renewal_contract(renewal_id)


def schedule_renewal_signing(renewal_id, *, attempt_id=None, followup_only=False):
    if not getattr(settings, "HR_RENEWAL_ISSUANCE_ENABLED", False):
        return
    if not followup_only and _legacy_renewal_launch_blocked(renewal_id):
        has_in_flight_legacy = (
            RenewalSigningAttempt.objects.filter(renewal_id=renewal_id).exclude(task_id="").exists()
        )
        if not has_in_flight_legacy:
            return
    from ..tasks import process_renewal_signing_task

    def publish():
        try:
            process_renewal_signing_task.delay(
                renewal_id, attempt_id=attempt_id, followup_only=followup_only
            )
        except Exception:
            # The periodic sweep recovers committed work when the broker is unavailable.
            import logging

            logging.getLogger(__name__).warning(
                "renewal_queue_unavailable renewal_id=%s", renewal_id
            )

    transaction.on_commit(publish, robust=True)


def _eligible(record, person):
    details = record.details
    round_no = renewal_round(details)
    if (
        record.status != "ACTIVE"
        or person is None
        or person.status != "ACTIVE"
        or person.employment_status not in {"EMPLOYED", "LEAVING"}
    ):
        return False
    return (
        confirmation_source_ready(record)
        and details.get("stage") in {"待发放合同", "签署中", "已完成"}
        and renewal_type(details.get("employee_type")) is not None
        and details.get("employee_decision") == "同意续签"
        and details.get("employee_decision_round") == round_no
        and details.get("pm_decision") == "同意"
        and details.get("pm_decision_round") == round_no
        and (details.get("salary_snapshot") or {}).get("unit") == "元/天"
    )


def _event(record, event, *, issue=""):
    record_business_operation(
        actor=None,
        action="contract_renewal.signing_updated",
        object_type="contract_renewal",
        object_id=record.pk,
        after={
            "stage": record.details.get("stage"),
            "result": event,
            "round_no": renewal_round(record.details),
        },
        reason=issue,
    )
    from .renewal_notifications import schedule_renewal_event

    schedule_renewal_event(record, event)


@transaction.atomic
@sensitive_variables()
def _claim(renewal_id, provider, *, attempt_id=None, followup_only=False):
    lock_renewal_updates()
    record = ContractRenewal.objects.select_for_update().filter(pk=renewal_id).first()
    if record is None:
        return None
    person = (
        Person.objects.select_related("organization", "position", "work_location_ref")
        .filter(pk=record_person_id(record.details))
        .first()
    )
    attempts = RenewalSigningAttempt.objects.select_for_update().filter(renewal=record)
    attempt = (
        attempts.filter(pk=attempt_id)
        if attempt_id
        else attempts.filter(round_no=renewal_round(record.details))
    ).first()
    if followup_only and (attempt is None or not attempt.task_id):
        return None
    # 2.18.0 v1.1 §9.4：word_pdf 模式或 hybrid 已有新版在途/已签合同时，禁止新建旧模板续签发起；
    # 已有 task_id 的在途旧任务照常轮询与归档。
    if (attempt is None or not attempt.task_id) and _legacy_renewal_launch_blocked(record.pk):
        return None
    if (
        attempt is None
        and record.status == "ACTIVE"
        and record.details.get("stage") == "待发放合同"
        and (record.details.get("salary_snapshot") or {}).get("unit") != "元/天"
        and record.details.get("signing_issue") != "salary_snapshot_unconfirmed"
    ):
        record.details = {**record.details, "signing_issue": "salary_snapshot_unconfirmed"}
        record.save(update_fields=["details", "updated_at"])
        from .renewal_notifications import schedule_renewal_event

        schedule_renewal_event(record, "source_review")
        return None
    # Continue reading existing tasks after exit while preserving the ended workflow.
    if not _eligible(record, person) and (attempt is None or not attempt.task_id):
        return None
    if attempt is None and record.details.get("stage") != "待发放合同":
        return None
    if attempt is None:
        reference = f"mmos-renewal:{record.pk}:{renewal_round(record.details)}"
        attempt = RenewalSigningAttempt.objects.create(
            renewal=record,
            person=person,
            round_no=renewal_round(record.details),
            reference=reference,
        )
    now = timezone.now()
    if attempt.lease_until and attempt.lease_until > now:
        return None
    if attempt.state == "LAUNCHING":
        attempt.state, attempt.issue = "UNKNOWN", "launch_outcome_unknown"
        attempt.save(update_fields=["state", "issue", "updated_at"])
        _event(record, "issuance_failed", issue=attempt.issue)
        return None
    if (
        attempt.state == "UNKNOWN"
        or (
            attempt.state in {"REVOKED", "TERMINATED"}
            and not followup_only
            and not (
                record.details.get("stage") == "签署中"
                and record.details.get("non_renewal_request")
                and renewal_round(record.details) == attempt.round_no
            )
        )
        or attempt.attempt_count >= 3
    ):
        return None
    if (
        attempt.state == "COMPLETED"
        and attempt.contract
        and attempt.contract.details.get("pdf_path")
    ):
        if attempt.next_check_at is not None:
            attempt.next_check_at = None
            attempt.save(update_fields=["next_check_at", "updated_at"])
        return None
    if not attempt.task_id:
        try:
            from .renewal_discovery import verify_discovered_renewal

            verify_discovered_renewal(record, person)
            context = signing_context(person, record.details, attempt.reference)
            payload = provider.build_renewal_payload(context)
        except Exception:
            attempt.state, attempt.issue = "FAILED", "renewal_configuration_or_materials_missing"
            attempt.attempt_count += 1
            attempt.next_check_at = now + timedelta(minutes=5)
            attempt.save(
                update_fields=["state", "issue", "attempt_count", "next_check_at", "updated_at"]
            )
            _event(record, "issuance_failed", issue=attempt.issue)
            return None
        attempt.snapshot = {"context": context, "payload": payload}
        if attempt.contract_id is None:
            attempt.contract = EmploymentContract.objects.create(
                details={
                    "source": SOURCE,
                    "renewal_id": record.pk,
                    "round_no": attempt.round_no,
                    "person_id": person.pk,
                    "reference": attempt.reference,
                    "state": "launch_pending",
                    "contract_type": record.details.get("renewal_type"),
                    "contract_category": "MAIN",
                    "contract_form": "电子签署",
                    "affiliation": context["config"]["signing_company"],
                    "terms": {
                        "term_type": "fixed",
                        "starts_on": record.details.get("renewal_starts_on"),
                        "ends_on": record.details.get("renewal_ends_on"),
                    },
                    "salary_snapshot": record.details["salary_snapshot"],
                }
            )
        attempt.state = "LAUNCHING"
    attempt.lease, attempt.lease_until = uuid4(), now + timedelta(minutes=2)
    attempt.save()
    return attempt.pk, attempt.lease, attempt.task_id, attempt.snapshot.get("payload")


@transaction.atomic
def _launch_result(pk, lease, task_id):
    lock_renewal_updates()
    attempt = RenewalSigningAttempt.objects.select_for_update().get(pk=pk)
    if attempt.lease != lease or attempt.state != "LAUNCHING":
        return
    if not isinstance(task_id, str) or not task_id.strip() or len(task_id) > 128:
        raise ValueError("renewal_task_id_invalid")
    attempt.task_id, attempt.state, attempt.issue = task_id.strip(), "LAUNCHED", ""
    attempt.save(update_fields=["task_id", "state", "issue", "updated_at"])
    contract = EmploymentContract.objects.select_for_update().get(pk=attempt.contract_id)
    contract.details = {**contract.details, "task_id": attempt.task_id, "state": "launched"}
    contract.save(update_fields=["details", "updated_at"])
    record = ContractRenewal.objects.select_for_update().get(pk=attempt.renewal_id)
    if (
        record.details.get("stage") == "待发放合同"
        and renewal_round(record.details) == attempt.round_no
    ):
        record.details = {
            **record.details,
            "stage": "签署中",
            "stage_entered_at": timezone.now().isoformat(),
            "record_version": record_version(record.details) + 1,
            "new_contract_id": contract.pk,
            "signing_task_status": "launched",
            "file_state": "待归档",
        }
        record.save(update_fields=["details", "updated_at"])
    _event(record, "issued")


@transaction.atomic
def _failure(pk, lease, *, launching):
    lock_renewal_updates()
    attempt = RenewalSigningAttempt.objects.select_for_update().get(pk=pk)
    if attempt.lease != lease:
        return
    attempt.issue = "launch_outcome_unknown" if launching else "provider_read_or_archive_failed"
    if launching:
        attempt.state = "UNKNOWN"
    attempt.attempt_count += 1
    attempt.lease, attempt.lease_until = None, None
    attempt.next_check_at = timezone.now() + timedelta(minutes=5)
    attempt.save()
    record = ContractRenewal.objects.select_for_update().get(pk=attempt.renewal_id)
    _event(
        record,
        "archive_failed" if attempt.state == "COMPLETED" else "issuance_failed",
        issue=attempt.issue,
    )


@transaction.atomic
def _apply_result(pk, lease, result):
    lock_renewal_updates()
    attempt = RenewalSigningAttempt.objects.select_for_update().get(pk=pk)
    if attempt.lease != lease:
        return False
    if not isinstance(result, DirectContractResult) or (
        result.task_id,
        result.person_id,
        result.reference,
    ) != (attempt.task_id, attempt.person_id, attempt.reference):
        raise ValueError("renewal_result_unmatched")
    if result.completed_at and timezone.is_naive(result.completed_at):
        raise ValueError("renewal_completion_time_invalid")
    record = ContractRenewal.objects.select_for_update().get(pk=attempt.renewal_id)
    contract = EmploymentContract.objects.select_for_update().get(pk=attempt.contract_id)
    person = Person.objects.filter(pk=attempt.person_id).first()
    before = (
        attempt.state,
        attempt.issue,
        contract.details.get("provider_status"),
        record.details.get("stage"),
        contract.details.get("state"),
    )
    if attempt.issue in {
        "provider_read_or_archive_failed",
        "renewal_configuration_or_materials_missing",
    }:
        attempt.issue = ""
    contract.details = {
        **contract.details,
        "provider_status": result.raw_status,
        "result_read_at": timezone.now().isoformat(),
    }
    current = (
        renewal_round(record.details) == attempt.round_no
        and record.status == "ACTIVE"
        and record.details.get("stage") in {"待发放合同", "签署中", "已完成"}
    )
    current = (
        current and person and person.status == "ACTIVE" and person.employment_status != "LEFT"
    )
    signed = result.task_completed is True and result.completed_at is not None
    archive_ready = False
    if signed:
        if attempt.state in {"REVOKED", "TERMINATED"}:
            attempt.issue = "terminal_result_conflict"
            contract.details = {
                **contract.details,
                "terminal_result_conflict": True,
                "conflicting_signed_evidence": {
                    "completed_at": result.completed_at.isoformat(),
                    "contract_number": result.contract_number,
                    "signing_company": result.signing_company,
                    "provider_status": result.raw_status,
                    "observed_at": timezone.now().isoformat(),
                },
            }
        else:
            attempt.state = "COMPLETED"
            archive_ready = True
            existing_number = contract.details.get("contract_number") or None
            incoming_number = result.contract_number or None
            if existing_number and incoming_number and existing_number != incoming_number:
                attempt.issue = "signed_metadata_conflict"
            effective_number = existing_number or incoming_number

            existing_company = contract.details.get("signing_company") or None
            incoming_company = result.signing_company or None
            if existing_company and incoming_company and existing_company != incoming_company:
                attempt.issue = "signed_metadata_conflict"
            effective_company = existing_company or incoming_company

            existing_signed_at = contract.details.get("signed_at") or None
            effective_signed_at = existing_signed_at or result.completed_at.isoformat()

            contract.details = {
                **contract.details,
                "state": "signed",
                "signature_status": "signed",
                "signed_at": effective_signed_at,
                "contract_number": effective_number,
                "formal_task_completed": True,
                "signing_company": effective_company,
            }
        if current and attempt.issue != "terminal_result_conflict":
            original_id = record.details.get("original_contract_id") or (
                record.details.get("original_contract") or {}
            ).get("id")
            effective = contract.details["terms"]["starts_on"]
            original = EmploymentContract.objects.select_for_update().filter(pk=original_id).first()
            if (
                original
                and record_person_id(original.details) == attempt.person_id
                and original.pk != contract.pk
            ):
                original.details = {
                    **original.details,
                    "terms": {
                        **(original.details.get("terms") or {}),
                        "replacement_effective_on": effective,
                    },
                    "replacement": {
                        "replacement_contract_id": contract.pk,
                        "effective_on": effective,
                        "renewal_id": record.pk,
                    },
                }
                original.save(update_fields=["details", "updated_at"])
            contract.details.update(
                replaces_contract_id=original_id, replacement_effective_on=effective
            )
            record.details = {
                **record.details,
                "stage": "已完成",
                "decision": "已完成",
                "record_version": record_version(record.details)
                + (record.details.get("stage") != "已完成"),
                "new_contract_id": contract.pk,
                "contract_number": effective_number or record.details.get("contract_number"),
                "contract_completed_at": effective_signed_at,
                "signing_task_status": result.raw_status,
                "signing_company": effective_company or record.details.get("signing_company"),
                "file_state": "已归档" if contract.details.get("pdf_path") else "待归档",
                "replacement": {
                    "original_contract_id": original_id,
                    "new_contract_id": contract.pk,
                    "effective_on": effective,
                },
                "assignee_name": None,
                "assignee_kind": None,
            }
        elif attempt.issue != "terminal_result_conflict":
            attempt.issue = "late_signature_requires_review"
    elif attempt.state == "COMPLETED":
        # An old partial or terminal event cannot undo a verified completed contract.
        attempt.issue = "late_provider_result_ignored"
    elif result.raw_status in FINAL_VENDOR_FAILURE:
        attempt.state = "REVOKED" if result.raw_status == "revoked" else "TERMINATED"
        contract.details.update(state="terminated", provider_terminal=True)
        if current and record.details.get("non_renewal_request"):
            attempt.issue = ""
            record.details = {
                **record.details,
                "stage": "不续签",
                "decision": "不续签",
                "record_version": record_version(record.details) + 1,
                "signing_task_status": result.raw_status,
                "assignee_name": None,
                "assignee_kind": None,
            }
        elif record.details.get("stage") != "不续签":
            attempt.issue = "provider_terminal_requires_review"
    elif current:
        record.details = {**record.details, "signing_task_status": result.raw_status}
    record.save(update_fields=["details", "updated_at"])
    contract.save(update_fields=["details", "updated_at"])
    attempt.save()
    if archive_ready and person is not None:
        # 2.10.0 §4.7：离职生效后（含同档复聘）收到旧任期迟到签署结果，按对应离职生效日结束执行。
        apply_late_signature_exit(
            contract,
            person_id=person.pk,
            reason="离职生效后收到续签迟到签署结果，按对应任职离职生效日结束合同执行",
        )
    after = (
        attempt.state,
        attempt.issue,
        contract.details.get("provider_status"),
        record.details.get("stage"),
        contract.details.get("state"),
    )
    if before != after:
        event = "signing_progress"
        if attempt.issue in {
            "late_signature_requires_review",
            "terminal_result_conflict",
            "provider_terminal_requires_review",
            "signed_metadata_conflict",
        }:
            event = "source_review"
        elif archive_ready and current:
            event = "completed"
        elif record.details.get("stage") == "不续签":
            event = "not_renewed"
        _event(record, event, issue=attempt.issue)
    return archive_ready


def _archive(pk, lease, provider):
    attempt = RenewalSigningAttempt.objects.select_related("contract").get(pk=pk)
    if attempt.contract.details.get("pdf_path") and default_storage.exists(
        attempt.contract.details["pdf_path"]
    ):
        return
    content = provider.read_signed_pdf(attempt.task_id)
    if not content or not integration.validate_direct_contract_pdf(content):
        raise ValueError("signed_pdf_invalid")
    digest = hashlib.sha256(content).hexdigest()
    path = f"hr/renewals/{attempt.renewal_id}/{attempt.round_no}/{digest}.pdf"
    if not default_storage.exists(path):
        path = default_storage.save(path, ContentFile(content))
    with transaction.atomic():
        lock_renewal_updates()
        attempt = RenewalSigningAttempt.objects.select_for_update().get(pk=pk)
        if attempt.lease != lease:
            return
        contract = EmploymentContract.objects.select_for_update().get(pk=attempt.contract_id)
        contract.details = {
            **contract.details,
            "pdf_path": path,
            "pdf_sha256": digest,
            "file_state": "已归档",
        }
        contract.save(update_fields=["details", "updated_at"])
        record = ContractRenewal.objects.select_for_update().get(pk=attempt.renewal_id)
        if (
            renewal_round(record.details) == attempt.round_no
            and record.details.get("new_contract_id") == contract.pk
        ):
            record.details = {**record.details, "file_state": "已归档"}
            record.save(update_fields=["details", "updated_at"])
        if attempt.issue == "provider_read_or_archive_failed":
            attempt.issue = ""
        attempt.save(update_fields=["issue", "updated_at"])
        _event(record, "archived")


def process_renewal_signing(renewal_id, *, provider=None, attempt_id=None, followup_only=False):
    if not getattr(settings, "HR_RENEWAL_ISSUANCE_ENABLED", False):
        return {"state": "DISABLED"}
    if provider is None:
        try:
            provider = integration.get_renewal_contract_provider()
        except Exception:
            provider = None
    claim = _claim(renewal_id, provider, attempt_id=attempt_id, followup_only=followup_only)
    if claim is None:
        return {"state": "NO_WORK"}
    pk, lease, task_id, payload = claim
    launching = not task_id
    try:
        if launching:
            task_id = provider.launch(payload)
            _launch_result(pk, lease, task_id)
            launching = False
        result = provider.read_result(task_id)
        if _apply_result(pk, lease, result):
            _archive(pk, lease, provider)
    except Exception:
        _failure(pk, lease, launching=launching)
        return {"state": "NEEDS_REVIEW" if launching else "RETRY_PENDING"}
    with transaction.atomic():
        attempt = (
            RenewalSigningAttempt.objects.select_for_update(of=("self",))
            .select_related("contract")
            .get(pk=pk)
        )
        if attempt.lease == lease:
            attempt.lease, attempt.lease_until = None, None
            attempt.attempt_count = 0
            archived = bool(
                attempt.state == "COMPLETED"
                and attempt.contract
                and attempt.contract.details.get("pdf_path")
            )
            terminal = attempt.state in {"UNKNOWN", "REVOKED", "TERMINATED"}
            attempt.next_check_at = (
                None if archived or terminal else timezone.now() + timedelta(minutes=5)
            )
            attempt.save()
    return {"state": "PROCESSED"}


def maintain_renewal_signing():
    now = timezone.now()
    scheduled_attempt_ids = set()
    records = ContractRenewal.objects.filter(
        status="ACTIVE", details__stage__in=["待发放合同", "签署中", "已完成"]
    ).exclude(details__stage="已完成", details__file_state="已归档")
    for record_id, details in records.values_list("pk", "details"):
        round_no = renewal_round(details)
        attempt = (
            RenewalSigningAttempt.objects.select_related("contract")
            .filter(renewal_id=record_id, round_no=round_no)
            .first()
        )
        if attempt is None:
            if not _legacy_renewal_launch_blocked(record_id):
                schedule_renewal_signing(record_id)
            continue
        non_renewal_pending = bool(
            details.get("stage") == "签署中" and details.get("non_renewal_request")
        )
        if (
            attempt.state == "UNKNOWN"
            or (attempt.state in {"REVOKED", "TERMINATED"} and not non_renewal_pending)
            or attempt.attempt_count >= 3
            or (
                attempt.state == "COMPLETED"
                and attempt.contract
                and attempt.contract.details.get("pdf_path")
            )
            or (not attempt.task_id and _legacy_renewal_launch_blocked(record_id))
        ):
            continue
        if attempt.next_check_at is None or attempt.next_check_at <= now:
            schedule_renewal_signing(record_id)
            scheduled_attempt_ids.add(attempt.pk)
    # 离职停用或多轮重启等场景下，已发出的续签签署任务仍需继续跟进迟到签署结果与 PDF 归档。
    late_attempts = (
        RenewalSigningAttempt.objects.exclude(pk__in=scheduled_attempt_ids)
        .exclude(task_id="")
        .filter(attempt_count__lt=3)
        .filter(Q(next_check_at__isnull=True) | Q(next_check_at__lte=now))
        .filter(
            Q(state="LAUNCHED")
            | (
                Q(state="COMPLETED", contract__isnull=False)
                & (
                    ~Q(contract__details__has_key="pdf_path")
                    | Q(contract__details__pdf_path__in=[None, ""])
                )
            )
        )
        .values_list("renewal_id", "pk")
    )
    for renewal_id, attempt_id in late_attempts:
        schedule_renewal_signing(renewal_id, attempt_id=attempt_id, followup_only=True)


def _managed(actor, renewal_id, expected_round, expected_version, *, lock=True):
    from django.core.exceptions import PermissionDenied

    from .contract_renewals import _visible_people
    from .onboarding_access import permits_contract_action

    if not permits_contract_action(actor, "hr.change_employmentcontract"):
        raise PermissionDenied
    queryset = ContractRenewal.objects.select_for_update() if lock else ContractRenewal.objects
    record = queryset.filter(pk=renewal_id).first()
    if (
        record is None
        or not _visible_people(actor).filter(pk=record_person_id(record.details)).exists()
    ):
        raise HttpError(404, "续签记录不存在")
    if (renewal_round(record.details), record_version(record.details)) != (
        expected_round,
        expected_version,
    ):
        raise HttpError(409, "续签记录或轮次已变化，请刷新")
    return record


def manage_renewal_signing(
    actor, renewal_id, *, action, expected_round, expected_version, reason, task_id=None
):
    recovered_result = None
    clean_task_id = task_id.strip() if isinstance(task_id, str) else ""
    if action == "recover_task":
        record = _managed(actor, renewal_id, expected_round, expected_version, lock=False)
        if not reason.strip():
            raise HttpError(422, "请填写办理依据")
        attempt = RenewalSigningAttempt.objects.filter(
            renewal=record, round_no=expected_round
        ).first()
        if attempt is None or attempt.state != "UNKNOWN" or not clean_task_id:
            raise HttpError(409, "当前没有待核实的原发放请求")
        try:
            provider = integration.get_renewal_contract_provider()
            if provider is None:
                raise ValueError("provider_unconfigured")
            recovered_result = provider.read_result(clean_task_id)
        except HttpError:
            raise
        except Exception:
            raise HttpError(503, "暂时无法核对法大大续签任务，请稍后重试") from None
    return _commit_manage_renewal_signing(
        actor,
        renewal_id,
        action=action,
        expected_round=expected_round,
        expected_version=expected_version,
        reason=reason,
        task_id=clean_task_id,
        recovered_result=recovered_result,
    )


@transaction.atomic
def _commit_manage_renewal_signing(
    actor,
    renewal_id,
    *,
    action,
    expected_round,
    expected_version,
    reason,
    task_id="",
    recovered_result=None,
):
    lock_renewal_updates()
    record = _managed(actor, renewal_id, expected_round, expected_version, lock=True)
    reason = reason.strip()
    if not reason:
        raise HttpError(422, "请填写办理依据")
    if action == "retry_notifications":
        from .renewal_notifications import _queue_delivery

        notices = record.notifications.select_for_update().filter(
            round_no=expected_round, state__in=["FAILED", "BLOCKED"]
        )
        for notice in notices:
            notice.state, notice.attempts, notice.issue = "QUEUED", 0, ""
            notice.save(update_fields=["state", "attempts", "issue", "updated_at"])
            _queue_delivery(notice.pk)
        record_business_operation(
            actor=actor,
            action="contract_renewal.signing_managed",
            object_type="contract_renewal",
            object_id=record.pk,
            after={
                "round_no": expected_round,
                "result": action,
                "stage": record.details.get("stage"),
            },
            reason=reason,
        )
        return {"queued": True}
    attempt = (
        RenewalSigningAttempt.objects.select_for_update()
        .filter(renewal=record, round_no=expected_round)
        .first()
    )
    if action == "request_non_renewal":
        if (
            attempt is None
            or not attempt.task_id
            or attempt.state == "COMPLETED"
            or record.details.get("stage") != "签署中"
        ):
            raise HttpError(409, "当前签署阶段不能办理撤销终止核对")
        record.details = {
            **record.details,
            "non_renewal_request": {
                "reason": reason,
                "actor_id": actor.pk,
                "requested_at": timezone.now().isoformat(),
            },
            "record_version": record_version(record.details) + 1,
        }
        record.save(update_fields=["details", "updated_at"])
    elif action == "recover_task":
        if attempt is None or attempt.state != "UNKNOWN" or not task_id:
            raise HttpError(409, "当前没有待核实的原发放请求")
        if (
            not isinstance(recovered_result, DirectContractResult)
            or (
                recovered_result.task_id,
                recovered_result.reference,
                recovered_result.person_id,
            )
            != (task_id, attempt.reference, attempt.person_id)
            or (
                recovered_result.completed_at is not None
                and timezone.is_naive(recovered_result.completed_at)
            )
            or RenewalSigningAttempt.objects.filter(task_id=task_id).exclude(pk=attempt.pk).exists()
        ):
            raise HttpError(409, "任务与原续签请求或人员不匹配")
        attempt.task_id, attempt.state, attempt.issue = task_id, "LAUNCHED", ""
        contract = EmploymentContract.objects.select_for_update().get(pk=attempt.contract_id)
        contract.details = {**contract.details, "task_id": task_id, "state": "launched"}
        contract.save(update_fields=["details", "updated_at"])
        if record.details.get("stage") == "待发放合同":
            record.details = {
                **record.details,
                "stage": "签署中",
                "stage_entered_at": timezone.now().isoformat(),
                "new_contract_id": contract.pk,
                "signing_task_status": "launched",
                "file_state": "待归档",
                "record_version": record_version(record.details) + 1,
            }
            record.save(update_fields=["details", "updated_at"])
    elif action != "retry":
        raise HttpError(422, "未知续签签署操作")
    if action == "retry" and (attempt is None or not attempt.task_id):
        if getattr(settings, "CONTRACT_SIGNING_MODE", "hybrid") == "word_pdf":
            raise HttpError(409, "当前为新版合同签署模式，请通过合同管理发起续签合同")
        if _has_active_or_signed_word_pdf_renewal_contract(record.pk):
            raise HttpError(409, "该续签单已通过新版合同流程发起或完成签署，不能重复发起旧模板续签")
    if attempt:
        if action == "retry" and attempt.state in {"UNKNOWN", "LAUNCHING", "REVOKED", "TERMINATED"}:
            raise HttpError(409, "请先核实原任务结果，不能重复发放合同")
        attempt.attempt_count, attempt.next_check_at = 0, None
        attempt.save()
    record_business_operation(
        actor=actor,
        action="contract_renewal.signing_managed",
        object_type="contract_renewal",
        object_id=record.pk,
        after={"round_no": expected_round, "result": action, "stage": record.details.get("stage")},
        reason=reason,
    )
    schedule_renewal_signing(record.pk)
    return {"queued": True}
