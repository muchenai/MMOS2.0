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

    transaction.on_commit(lambda: verify_onboarding_feishu_activation_task.delay(onboarding_id))


@transaction.atomic
def bind_onboarding_feishu_account(
    onboarding_id, *, tenant_key, open_id, employee_no, created_at=None
):
    """Record the verified company account returned for this case by provisioning."""
    if not settings.FEISHU_ONBOARDING_ACTIVATION_ENABLED:
        return False
    if not re.fullmatch(r"ou_[A-Za-z0-9_-]{1,125}", open_id) or not re.fullmatch(
        r"\S{1,64}", employee_no
    ):
        raise ValueError("Invalid company account identity")
    if created_at is not None and (timezone.is_naive(created_at) or created_at > timezone.now()):
        raise ValueError("Invalid verified company account creation timestamp")
    app_id = integration_services.onboarding_directory_app_id(tenant_key)
    row = _active_cases().select_for_update().get(pk=onboarding_id)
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
        if created_at is None or previous.get("created_at"):
            return False
    account = previous or {**identity, "activation_status": "waiting"}
    if created_at is not None:
        account = {**account, "created_at": created_at.isoformat()}
    row.details = {**row.details, ACCOUNT: account}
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
    try:
        status = integration_services.read_onboarding_account_activation(**identity)
        result = _apply_activation(onboarding_id, identity, status)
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
def _apply_activation(onboarding_id, identity, status):
    from ..services import request_direct_onboarding_contract
    from .direct_onboarding_contract import FOLLOWUP_INTERVAL

    row = _pending().select_for_update().filter(pk=onboarding_id).first()
    if row is None or any(
        row.details[ACCOUNT].get(key) != value for key, value in identity.items()
    ):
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
        "checked_at": now.isoformat(),
    }
    local_account = row.details.get("local_account", {"status": "pending"})
    abandoned_at = local_account.get("abandoned_at")
    if account.get("created_at"):
        outcome = account_activation_timeout(
            created_at=parse_datetime(account["created_at"]),
            checked_at=now,
            account_activated={"activated": True, "waiting": False}.get(status),
            already_built=row.person_id is not None,
            already_abandoned=bool(abandoned_at),
        )
        account["activation_timeout"] = outcome.value
        if outcome == ActivationTimeout.ABANDONED and not abandoned_at:
            abandoned_at = now.isoformat()
            local_account = {**local_account, "abandoned_at": abandoned_at}
            logger.warning(
                "onboarding_activation onboarding_id=%s result=timeout_abandoned", row.pk
            )
    row.details = {**row.details, ACCOUNT: account, "local_account": local_account}
    launch_requested = status == "activated" and not abandoned_at
    if launch_requested:
        row.next_contract_launch_at = now + FOLLOWUP_INTERVAL
    row.save(update_fields=["details", "updated_at", "next_contract_launch_at"])
    if launch_requested:
        request_direct_onboarding_contract(row.pk)
    return status
