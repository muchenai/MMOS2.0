"""Bounded local-observation display refresh, fenced by a verified HR receipt."""

from datetime import datetime, timedelta
from math import ceil
from time import monotonic
from uuid import uuid4

from django.db import transaction
from django.db.models import Exists, OuterRef, Subquery
from django.utils import timezone

from ..models import ApprovalDisplayMetadata, FeishuPersonMapping, PersonIdentityLinkItem
from . import approval_display_metadata as metadata
from .approval_display_access import current_event, display_configs, display_events
from .person_link_access import _receipt_rows, person_link_configs


def _verified(item):
    config = person_link_configs().get("hr")
    if not config or not display_configs().filter(pk=config.pk).exists():
        return None
    mapping = (
        FeishuPersonMapping.objects.filter(
            person_id=item.person_id, app_id=config.app_id, tenant_id=config.tenant_id
        )
        .annotate(verified=Exists(_receipt_rows("hr", config).filter(pk=item.pk)))
        .filter(verified=True)
        .first()
    )
    return (config, mapping) if mapping else None


def enqueue_person_link_refresh(item_id):
    from ..tasks import refresh_person_link_approvals_task

    try:
        refresh_person_link_approvals_task.delay(item_id)
    except Exception:
        _queue_failed(item_id)


@transaction.atomic
def _queue_failed(item_id, token=None):
    item = PersonIdentityLinkItem.objects.select_for_update().get(pk=item_id)
    if item.display_refresh_status == "PENDING" and (
        token is None or item.display_refresh_context.get("token") == token
    ):
        item.display_refresh_status = "FAILED"
        item.display_refresh_context["error_code"] = "queue_unavailable"
        item.save(update_fields=["display_refresh_status", "display_refresh_context", "updated_at"])


def _queue_recovery(item_id, token):
    from ..tasks import refresh_person_link_approvals_task

    with transaction.atomic():
        item = PersonIdentityLinkItem.objects.select_for_update().get(pk=item_id)
        state = item.display_refresh_context
        if (
            item.display_refresh_status != "PENDING"
            or state.get("token") != token
            or state.get("recovery_token") == token
        ):
            return
        countdown = max(
            1,
            ceil((datetime.fromisoformat(state["lease_until"]) - timezone.now()).total_seconds())
            + 1,
        )
    try:
        refresh_person_link_approvals_task.apply_async(args=[item_id], countdown=countdown)
    except Exception:
        _queue_failed(item_id, token)
        return
    # Mark only after broker acceptance. If the worker dies before publication,
    # another late-ACK redelivery can still request recovery for this lease.
    with transaction.atomic():
        item = PersonIdentityLinkItem.objects.select_for_update().get(pk=item_id)
        if (
            item.display_refresh_status == "PENDING"
            and item.display_refresh_context.get("token") == token
        ):
            item.display_refresh_context["recovery_token"] = token
            item.save(update_fields=["display_refresh_context", "updated_at"])


def _request_recovery(item):
    token = item.display_refresh_context["token"]
    if item.display_refresh_context.get("recovery_token") != token:
        transaction.on_commit(lambda: _queue_recovery(item.pk, token))


def _candidates(config, person_id):
    latest = (
        display_events()
        .filter(config=config)
        .order_by("config_id", "instance_code", "-event_version", "-pk")
        .distinct("config_id", "instance_code")
    )
    # Existing bindings use the person index. Unmatched projections and unread
    # locally received instances are inspected without writing unrelated metadata.
    unrelated = ApprovalDisplayMetadata.objects.filter(
        config=config, instance_code=OuterRef("instance_code"), person_mapping__isnull=False
    ).exclude(person_mapping__person_id=person_id)
    return (
        display_events()
        .filter(config=config, pk__in=Subquery(latest.values("pk")))
        .filter(~Exists(unrelated))
        .order_by("pk")
    )


@transaction.atomic
def _claim(item_id):
    item = PersonIdentityLinkItem.objects.select_for_update().get(pk=item_id)
    if item.display_refresh_status != "PENDING":
        return None
    state = item.display_refresh_context
    if state.get("lease_until", "") > timezone.now().isoformat():
        _request_recovery(item)
        return None
    verified = _verified(item)
    if not verified:
        item.display_refresh_status = "FAILED"
        state["error_code"] = "verified_hr_receipt_unavailable"
    else:
        config, mapping = verified
        if not state:
            state.update(
                cursor=0,
                ceiling=display_events()
                .filter(config=config)
                .order_by("-pk")
                .values_list("pk", flat=True)
                .first()
                or 0,
                check_version=config.version,
                attempt=0,
            )
        if state["check_version"] != config.version or state["attempt"] >= 4:
            item.display_refresh_status = "FAILED"
            state["error_code"] = (
                "refresh_basis_changed" if state["attempt"] < 4 else "refresh_retries_exhausted"
            )
        else:
            state.update(
                attempt=state["attempt"] + 1,
                token=uuid4().hex,
                lease_until=(timezone.now() + timedelta(seconds=120)).isoformat(),
            )
            state.pop("recovery_token", None)
    item.save(update_fields=["display_refresh_status", "display_refresh_context", "updated_at"])
    if item.display_refresh_status == "FAILED":
        return None
    return item, config, mapping, state["token"]


@transaction.atomic
def _progress(item_id, token, *, cursor=None, complete=False, error=None):
    item = PersonIdentityLinkItem.objects.select_for_update().get(pk=item_id)
    state = item.display_refresh_context
    if item.display_refresh_status != "PENDING" or state.get("token") != token:
        return False
    if state.get("lease_until", "") <= timezone.now().isoformat():
        _request_recovery(item)
        return False
    advanced = cursor is not None and cursor > state["cursor"]
    if cursor is not None:
        state["cursor"] = cursor
    if error is not None:
        state["error_code"] = (
            error.code if error.code in metadata.SAFE_ERRORS else "approval_display_invalid"
        )
        if not error.retryable or state["attempt"] >= 4:
            item.display_refresh_status = "FAILED"
    elif complete:
        item.display_refresh_status = "SUCCEEDED"
        state["error_code"] = ""
    elif advanced:
        state["attempt"] = 0
    elif state["attempt"] >= 4:
        item.display_refresh_status = "FAILED"
        state["error_code"] = "refresh_budget_exhausted"
    state.pop("token", None)
    state.pop("lease_until", None)
    state.pop("recovery_token", None)
    item.save(update_fields=["display_refresh_status", "display_refresh_context", "updated_at"])
    if item.display_refresh_status == "PENDING":
        transaction.on_commit(lambda: enqueue_person_link_refresh(item_id))
    return True


@transaction.atomic
def _apply(item_id, token, event_id, payload, check_version):
    item = PersonIdentityLinkItem.objects.select_for_update().get(pk=item_id)
    state = item.display_refresh_context
    if item.display_refresh_status != "PENDING" or state.get("token") != token:
        return False
    if state.get("lease_until", "") <= timezone.now().isoformat():
        _request_recovery(item)
        return False
    receipt = item.execution_receipt.get("hr", {})
    if not display_configs().select_for_update().filter(
        pk=receipt.get("config_id"), version=check_version
    ).exists() or not _verified(item):
        raise metadata.ApprovalReadError("approval_display_stale")
    current = current_event(event_id)
    if (
        current is not None
        and metadata._expected_subject(current, payload, receipt)
        and (
            metadata.enrich_approval_display(event_id, _payload=payload, _expected_receipt=receipt)
            is None
        )
    ):
        raise metadata.ApprovalReadError("approval_display_stale", retryable=True)
    return True


def refresh_person_link_approvals(item_id: int) -> None:
    if type(item_id) is not int or item_id < 1:
        raise ValueError("Invalid person-link item ID")
    claim = _claim(item_id)
    if claim is None:
        return
    item, config, mapping, token = claim
    state = item.display_refresh_context
    cursor = state["cursor"]
    deadline = monotonic() + 90
    rows = list(
        _candidates(config, item.person_id).filter(pk__gt=cursor, pk__lte=state["ceiling"])[:20]
    )
    try:
        for row in rows:
            if monotonic() >= deadline:
                break
            current = current_event(row.pk)
            if current is not None:
                payload = metadata.FeishuApprovalClient(
                    app_id=config.app_id
                ).fetch_display_metadata(current.instance_code, current.approval_code)
                if not _apply(item_id, token, row.pk, payload, state["check_version"]):
                    return
            cursor = row.pk
        more = (
            _candidates(config, item.person_id)
            .filter(pk__gt=cursor, pk__lte=state["ceiling"])
            .exists()
        )
        _progress(item_id, token, cursor=cursor, complete=not more)
    except metadata.ApprovalReadError as exc:
        _progress(item_id, token, cursor=cursor, error=exc)
    except Exception:
        _progress(
            item_id,
            token,
            cursor=cursor,
            error=metadata.ApprovalReadError("approval_display_invalid"),
        )
