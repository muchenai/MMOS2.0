"""Keep one authoritative Feishu activation result per onboarding case."""

import logging
import re
from time import monotonic

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.db.models.fields.json import KeyTextTransform
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from modules.integration import services as integration_services

from ..models import PendingOnboarding
from ..onboarding_policy import ActivationTimeout, account_activation_timeout

ACCOUNT = "feishu_account"
POLL_BATCH_SIZE = 100
logger = logging.getLogger("modules.hr.onboarding")


def _active_cases():
    return PendingOnboarding.objects.filter(status="ACTIVE").exclude(details__has_key="local_exit")


def _pending():
    return _active_cases().filter(
        details__feishu_account__activation_status__in=("waiting", "review")
    )


def _matching_cases(*, app_id, tenant_key, open_id):
    return _active_cases().filter(
        details__feishu_account__app_id=app_id,
        details__feishu_account__tenant_key=tenant_key,
        details__feishu_account__open_id=open_id,
    )


def _enqueue(onboarding_id):
    from ..tasks import verify_onboarding_feishu_activation_task

    transaction.on_commit(
        lambda: verify_onboarding_feishu_activation_task.delay(onboarding_id), robust=True
    )


@transaction.atomic
def bind_onboarding_feishu_account(
    onboarding_id, *, tenant_key, open_id, employee_no, created_at=None, evidence_source=None
):
    """Record the verified company account returned for this case by provisioning."""
    if not settings.FEISHU_ONBOARDING_ACTIVATION_ENABLED:
        return False
    if not re.fullmatch(r"ou_[A-Za-z0-9_-]{1,125}", open_id) or not re.fullmatch(
        r"\S{1,64}", employee_no
    ):
        raise ValueError("Invalid company account identity")
    if evidence_source not in (
        None,
        "existing_binding",
        "directory_match",
        "original_request",
        "create_receipt",
    ):
        raise ValueError("Invalid account evidence source")
    if created_at is not None and (timezone.is_naive(created_at) or created_at > timezone.now()):
        raise ValueError("Invalid verified company account creation timestamp")
    app_id = integration_services.onboarding_directory_app_id(tenant_key)
    row = _active_cases().select_for_update().get(pk=onboarding_id)
    if row.details.get("formal_candidate_source") and row.details.get("employee_no") != employee_no:
        raise ValueError("Company account does not match the reserved candidate number")
    if row.person_id and row.person.employee_no != employee_no:
        raise ValueError("Company account does not match the onboarding person")
    identity = {
        "app_id": app_id,
        "tenant_key": tenant_key,
        "open_id": open_id,
        "employee_no": employee_no,
    }
    previous = row.details.get(ACCOUNT)
    if previous:
        if any(previous.get(key) != value for key, value in identity.items()) or (
            created_at is not None
            and previous.get("created_at") is not None
            and parse_datetime(previous["created_at"]) != created_at
        ):
            raise ValueError("Onboarding account binding requires review")
        if (created_at is None or previous.get("created_at")) and (
            evidence_source is None or previous.get("evidence_source")
        ):
            return False
    account = previous or {**identity, "activation_status": "waiting"}
    if evidence_source and not account.get("evidence_source"):
        account = {**account, "evidence_source": evidence_source}
    if created_at is not None:
        account = {**account, "created_at": created_at.isoformat()}
    row.details = {**row.details, ACCOUNT: account}
    if row.details.get("formal_candidate_source"):
        row.details["feishu_account_creation_required"] = False
    row.save(update_fields=["details", "updated_at"])
    _enqueue(row.pk)
    return True


def enqueue_activation_for_feishu_event(*, app_id, tenant_key, open_id):
    if not settings.FEISHU_ONBOARDING_ACTIVATION_ENABLED:
        return
    cases = list(
        _matching_cases(app_id=app_id, tenant_key=tenant_key, open_id=open_id)
        .filter(details__feishu_account__activation_status__in=("waiting", "review"))
        .values_list("pk", flat=True)[:2]
    )
    if len(cases) == 1:
        _enqueue(cases[0])


def poll_onboarding_feishu_activation():
    if not settings.FEISHU_ONBOARDING_ACTIVATION_ENABLED:
        return 0
    cases = _pending().annotate(
        activation_checked_at=KeyTextTransform("checked_at", KeyTextTransform(ACCOUNT, "details"))
    )
    ids = list(
        cases.order_by(F("activation_checked_at").asc(nulls_first=True), "pk").values_list(
            "pk", flat=True
        )[:POLL_BATCH_SIZE]
    )
    for onboarding_id in ids:
        _enqueue(onboarding_id)
    return len(ids)


def verify_onboarding_feishu_activation(onboarding_id):
    if not settings.FEISHU_ONBOARDING_ACTIVATION_ENABLED:
        return "disabled"
    account = (
        _pending()
        .filter(pk=onboarding_id)
        .values_list("details__feishu_account", flat=True)
        .first()
    )
    if account is None:
        return "skipped"
    identity = {key: account[key] for key in ("app_id", "tenant_key", "open_id", "employee_no")}
    started = monotonic()
    read_started = timezone.now()
    try:
        status = integration_services.read_onboarding_account_activation(**identity)
        result = _apply_activation(onboarding_id, identity, status, read_started)
    except Exception:
        logger.warning(
            "onboarding_activation onboarding_id=%s result=failed elapsed_ms=%d",
            onboarding_id,
            (monotonic() - started) * 1000,
        )
        raise
    logger.info(
        "onboarding_activation onboarding_id=%s result=%s elapsed_ms=%d",
        onboarding_id,
        result,
        (monotonic() - started) * 1000,
    )
    return result


@transaction.atomic
def _apply_activation(onboarding_id, identity, status, read_started):
    from ..services import request_direct_onboarding_contract
    from .direct_onboarding_contract import FOLLOWUP_INTERVAL

    row = _pending().select_for_update().filter(pk=onboarding_id).first()
    if row is None or any(
        row.details[ACCOUNT].get(key) != value for key, value in identity.items()
    ):
        return "skipped"
    last_read = row.details[ACCOUNT].get("read_started_at")
    if last_read and parse_datetime(last_read) > read_started:
        return "skipped"
    others = _matching_cases(
        app_id=identity["app_id"], tenant_key=identity["tenant_key"], open_id=identity["open_id"]
    ).exclude(pk=row.pk)
    if others.exists() or (row.person_id and row.person.employee_no != identity["employee_no"]):
        status = "review"
    now = timezone.now()
    account = {
        **row.details[ACCOUNT],
        "activation_status": status,
        "read_started_at": read_started.isoformat(),
        "checked_at": now.isoformat(),
    }
    previous = row.details[ACCOUNT]
    if status in ("waiting", "activated"):
        account["last_confirmed_state"] = status
        account["last_confirmed_at"] = now.isoformat()
    elif previous.get("activation_status") in ("waiting", "activated") and previous.get(
        "checked_at"
    ):
        # Keep the last conclusive result when a later directory read is inconclusive.
        account["last_confirmed_state"] = previous["activation_status"]
        account["last_confirmed_at"] = previous["checked_at"]
    local_account = row.details.get("local_account", {"status": "pending"})
    abandoned_at = local_account.get("abandoned_at")
    if row.details.get("formal_candidate_source") or account.get("created_at"):
        outcome = account_activation_timeout(
            created_at=parse_datetime(account["created_at"]) if account.get("created_at") else None,
            # The provider's HTTP Date is precise to one second. Do not decide early
            # while the exact 72-hour boundary is still within that second.
            checked_at=(
                read_started.replace(microsecond=0)
                if account.get("evidence_source") == "create_receipt"
                else read_started
            ),
            account_activated={"activated": True, "waiting": False}.get(status),
            already_built=row.person_id is not None,
            already_abandoned=bool(abandoned_at),
        )
        account["activation_timeout"] = outcome.value
        if outcome == ActivationTimeout.ABANDONED and not abandoned_at:
            abandoned_at = now.isoformat()
            account["abandonment_evidence"] = {
                "created_at": account["created_at"],
                "observed_at": read_started.isoformat(),
                "activation_status": status,
                "employee_no": identity["employee_no"],
            }
            local_account = {**local_account, "abandoned_at": abandoned_at}
            logger.warning(
                "onboarding_activation onboarding_id=%s result=timeout_abandoned", row.pk
            )
    row.details = {**row.details, ACCOUNT: account, "local_account": local_account}
    launch_requested = (
        status == "activated"
        and not abandoned_at
        and row.details.get("hr_preparation", {}).get("hiring_intent") != "DECLINED"
    )
    if launch_requested:
        row.next_contract_launch_at = now + FOLLOWUP_INTERVAL
    row.save(update_fields=["details", "updated_at", "next_contract_launch_at"])
    from ..services import schedule_formal_onboarding_registration

    schedule_formal_onboarding_registration(row.pk)
    if launch_requested:
        request_direct_onboarding_contract(row.pk)
    return status
