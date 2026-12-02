"""Actor-bound previews and durable position groups with transaction savepoints."""

import hashlib
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, connection, transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from ninja.errors import HttpError
from pydantic import ValidationError

from modules.audit.services import record_business_operation
from modules.organization.models import Position

from ..models import PositionCostBatchRequest, PositionCostChange, PositionCostVersion
from ..schemas import PositionCostCommand, PositionCostEnvelopeCommand
from .december_cost_rates import DECEMBER
from .position_cost_access import authorize
from .position_cost_projection import cost_response, require_cost_input
from .position_cost_timeline import changed_cost_intervals, plan_cost_change

OPERATIONS = {"CREATE": "create", "UPDATE": "change", "DELETE": "delete"}


def _hash(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _signed(value):
    return salted_hmac(
        "payroll.position-cost-preview.v1", _hash(value), algorithm="sha256"
    ).hexdigest()


def _normalize(commands, *, historical_import=False):
    if not isinstance(commands, (list, tuple)) or not 1 <= len(commands) <= 300:
        raise HttpError(422, "每批需包含 1 至 300 条操作")
    try:
        result = []
        for command in commands:
            envelope = PositionCostEnvelopeCommand.model_validate(command).model_dump()
            try:
                result.append(
                    PositionCostCommand.model_validate(
                        envelope, context={"historical_import": historical_import}
                    ).model_dump()
                )
            except ValidationError:
                result.append({**envelope, "_invalid": True})
        return sorted(result, key=lambda row: (row["position_id"], row["month"], row["operation"]))
    except ValidationError:
        raise HttpError(422, "职位成本操作格式无效") from None


def _codes(commands, *, historical_import=False):
    # Imports are an independent authority; manual actions never inherit it.
    actions = (
        {"import"} if historical_import else {OPERATIONS[row["operation"]] for row in commands}
    )
    return [
        "payroll.view_position_costs",
        *("payroll." + action + "_position_costs" for action in sorted(actions)),
    ]


def _snapshot(rows):
    return [
        dict(
            id=row.pk,
            month=row.effective_month.strftime("%Y-%m"),
            daily_cost=format(row.daily_cost, ".2f") if row.daily_cost is not None else None,
            version=row.version,
            change_kind=row.change_kind,
            change_reference=str(row.change_reference) if row.change_reference else None,
            restores_id=row.restores_id,
            deleted_at=row.deleted_at.isoformat() if row.deleted_at else None,
            position_name=row.position_name,
            source_reference=row.source_reference,
        )
        for row in rows
    ]


def _timeline(snapshot):
    return {
        date.fromisoformat(row["month"] + "-01"): Decimal(row["daily_cost"])
        if row["daily_cost"] is not None
        else None
        for row in snapshot
        if row["deleted_at"] is None
    }


def _prepare(actor, commands, *, historical_import=False, lock=False, source_reference=""):
    codes = _codes(commands, historical_import=historical_import)
    actor, company_id = authorize(actor, *codes, lock=lock)
    require_cost_input(
        actor,
        ("position_name", "effective_month", "daily_cost")
        if historical_import or any(row["operation"] == "CREATE" for row in commands)
        else ("effective_month", "daily_cost")
        if any(row["operation"] != "DELETE" for row in commands)
        else ("effective_month",),
    )
    if lock:
        # Match mapping/import lock order: actor -> stream -> catalogue -> cost rows.
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [7163820051])
    positions = (
        Position.objects.select_related("company")
        .filter(pk__in={row["position_id"] for row in commands})
        .order_by("pk")
    )
    if lock:
        positions = positions.select_for_update(of=("self",))
    positions = list(positions)
    if len(positions) != len({row["position_id"] for row in commands}) or any(
        position.company_id is None
        or position.company.organization_type != "COMPANY"
        or company_id is not None
        and position.company_id != company_id
        for position in positions
    ):
        raise PermissionDenied
    groups = defaultdict(list)
    for command in commands:
        groups[command["position_id"]].append(command)
    snapshots, previews, internal = [], [], []
    for position in positions:
        rows = PositionCostVersion.objects.filter(position=position).order_by(
            "effective_month", "pk"
        )
        if lock:
            rows = rows.select_for_update()
        rows = list(rows)
        snapshot = _snapshot(rows)
        aliases = {position.position_name, *(row.position_name for row in rows)}
        unmapped = _snapshot(
            PositionCostVersion.objects.filter(
                position__isnull=True, position_name__in=aliases, deleted_at__isnull=True
            ).order_by("pk")
        )
        version = _hash(snapshot)
        after, intervals, error = snapshot, [], None
        try:
            if unmapped:
                raise ValueError("MAPPING_REQUIRED")
            after, intervals = _plan(position, snapshot, groups[position.pk])
        except ValueError as exc:
            error = str(exc)
        previews.append(
            dict(
                position_id=position.pk,
                before_version=version,
                before=snapshot,
                after=after,
                intervals=intervals,
                error=error,
            )
        )
        internal.append((position, rows, previews[-1]))
        snapshots.append(
            dict(
                position_id=position.pk,
                position_name=position.position_name,
                position_version=position.version,
                position_updated_at=position.updated_at.isoformat(),
                status=position.status,
                company_id=position.company_id,
                company_version=position.company.version,
                company_status=position.company.status,
                rows=snapshot,
                unmapped=unmapped,
            )
        )
    digest = _signed(
        dict(
            actor_id=actor.pk,
            company_id=company_id,
            permissions=codes,
            commands=commands,
            timelines=snapshots,
            source_reference=source_reference,
            historical_import=historical_import,
        )
    )
    visible_commands = [
        {key: value for key, value in row.items() if key != "_invalid"} for row in commands
    ]
    return (
        actor,
        company_id,
        codes,
        dict(digest=digest, commands=visible_commands, groups=previews),
        internal,
    )


def _plan(position, snapshot, commands):
    persisted = {row["month"]: row.copy() for row in snapshot if row["deleted_at"] is None}
    selected = {month: row.copy() for month, row in persisted.items()}
    original = _timeline(snapshot)
    months = [command["month"] for command in commands]
    if len(set(months)) != len(months):
        raise ValueError("DUPLICATE_MONTH")
    deleted_months = {command["month"] for command in commands if command["operation"] == "DELETE"}
    today = timezone.localdate().replace(day=1)
    for command in commands:
        if command.get("_invalid"):
            raise ValueError("INVALID_COMMAND")
        month = date.fromisoformat(command["month"] + "-01")
        if month >= DECEMBER:
            raise ValueError("USE_GRADE_COST_STANDARD")
        if command["mode"] == "MONTH_ONLY" and month != date(9999, 12, 1):
            next_year = month.year + (month.month == 12)
            next_month = 1 if month.month == 12 else month.month + 1
            if f"{next_year:04d}-{next_month:02d}" in deleted_months:
                raise ValueError("MONTH_ONLY_DELETE_BOUNDARY_CONFLICT")
        old = persisted.get(command["month"])
        if command["operation"] == "CREATE":
            if old is not None:
                raise ValueError("EXISTING_MONTH")
        elif old is None or old["version"] != command["expected_version"]:
            raise ValueError("VERSION_CONFLICT")
        if command["operation"] == "DELETE":
            del selected[command["month"]]
            continue
        if position.status != "ACTIVE" and month > today:
            raise ValueError("INACTIVE_POSITION_FUTURE")
        value = Decimal(command["daily_cost"]) if command["daily_cost"] is not None else None
        prior = _timeline(list(selected.values()))
        planned = plan_cost_change(prior, month=month, value=value, mode=command["mode"])
        selected[command["month"]] = dict(
            id=old["id"] if old else None,
            month=command["month"],
            daily_cost=command["daily_cost"],
            version=old["version"] + 1 if old else 1,
            change_kind=command["operation"],
            change_reference=None,
            restores_id=old["restores_id"] if old else None,
            deleted_at=None,
            position_name=position.position_name,
            source_reference=old["source_reference"] if old else "",
        )
        if command["mode"] == "MONTH_ONLY":
            recovery = (
                next(boundary for boundary in planned if boundary > month and boundary not in prior)
                if len(planned.keys() - prior.keys() - {month})
                else None
            )
            if recovery is not None and recovery < DECEMBER:
                key = recovery.strftime("%Y-%m")
                if key not in selected:
                    restored = planned[recovery]
                    selected[key] = dict(
                        id=None,
                        month=key,
                        daily_cost=format(restored, ".2f") if restored is not None else None,
                        version=1,
                        change_kind="RESTORE",
                        change_reference=None,
                        restores_id=None,
                        deleted_at=None,
                        position_name=position.position_name,
                        source_reference="",
                        restores_month=command["month"],
                    )
    after = [selected[key] for key in sorted(selected)]
    intervals = [
        dict(start=start.isoformat(), end=min(end or DECEMBER, DECEMBER).isoformat())
        for start, end in changed_cost_intervals(original, _timeline(after))
        if start < DECEMBER
    ]
    return after, intervals


@cost_response("preview")
def preview_position_cost_batch(actor, commands):
    from modules.annotation.services import preview_position_cost_impact

    commands = _normalize(commands)
    _, _, _, preview, groups = _prepare(actor, commands)
    for position, _, group in groups:
        group["impact"] = (
            preview_position_cost_impact(
                position_id=position.pk,
                company_id=position.company_id,
                intervals=group["intervals"],
            )
            if not group["error"]
            else None
        )
    return preview


def _persist_group(actor, request, position, rows, preview, commands, codes, source_reference):
    if preview["error"]:
        raise ValueError(preview["error"])
    change_id = uuid4()
    existing = {
        row.effective_month.strftime("%Y-%m"): row for row in rows if row.deleted_at is None
    }
    selected = {row["month"]: row for row in preview["after"]}
    changed_months = {command["month"] for command in commands}
    now = timezone.now()
    for month in sorted(existing.keys() - selected.keys()):
        row = existing[month]
        row.deleted_at, row.version, row.change_kind, row.change_reference = (
            now,
            row.version + 1,
            "DELETE",
            change_id,
        )
        row.save(
            update_fields=["deleted_at", "version", "change_kind", "change_reference", "updated_at"]
        )
    for month, entry in selected.items():
        if month in existing and month not in changed_months:
            continue
        row = existing.get(month)
        if row is None:
            row = PositionCostVersion(
                position=position, effective_month=date.fromisoformat(month + "-01")
            )
        row.position_name = position.position_name
        row.daily_cost = entry["daily_cost"]
        row.version = entry["version"]
        row.change_kind = entry["change_kind"]
        row.change_reference = change_id
        if source_reference:
            row.source_reference = source_reference
        if "restores_month" in entry:
            row.restores = existing[entry["restores_month"]]
        row.save()
        existing[month] = row
    after = _snapshot(
        PositionCostVersion.objects.filter(position=position).order_by("effective_month", "pk")
    )
    change = PositionCostChange.objects.create(
        id=change_id,
        position=position,
        company_id=position.company_id,
        actor=actor,
        request=request,
        commands=commands,
        before=preview["before"],
        after=after,
        intervals=preview["intervals"],
        before_version=preview["before_version"],
        after_version=_hash(after),
        recalculation_status="PENDING" if preview["intervals"] else "NOT_REQUIRED",
    )
    record_business_operation(
        actor=actor,
        action="position_cost_batch.applied",
        object_type="position_cost_change",
        object_id=request.pk,
        after=dict(
            change_id=str(change.pk),
            position_id=position.pk,
            company_id=position.company_id,
            changed_count=len(commands),
            interval_count=len(preview["intervals"]),
            before_version=change.before_version,
            after_version=change.after_version,
            permission_codes=codes,
        ),
    )
    return dict(
        position_id=position.pk,
        status="APPLIED",
        change_id=str(change.pk),
        recalculation_status=change.recalculation_status,
    )


@transaction.atomic
def _apply(
    actor,
    commands,
    *,
    preview_digest,
    idempotency_key,
    historical_import=False,
    source_reference="",
):
    commands = _normalize(commands, historical_import=historical_import)
    try:
        key = UUID(str(idempotency_key))
    except (TypeError, ValueError, AttributeError):
        raise HttpError(422, "幂等键必须为 UUID") from None
    actor, company_id, codes, preview, groups = _prepare(
        actor,
        commands,
        historical_import=historical_import,
        lock=True,
        source_reference=source_reference,
    )
    # _prepare can wait on stream, position and timeline locks. Re-read rights now.
    authorize(actor, *codes, lock=True)
    require_cost_input(
        actor,
        ("position_name", "effective_month", "daily_cost")
        if historical_import or any(row["operation"] == "CREATE" for row in commands)
        else ("effective_month", "daily_cost")
        if any(row["operation"] != "DELETE" for row in commands)
        else ("effective_month",),
    )
    payload_digest = _hash(
        dict(
            actor_id=actor.pk,
            company_id=company_id,
            commands=commands,
            preview_digest=preview_digest,
            historical_import=historical_import,
            source_reference=source_reference,
        )
    )
    receipt = PositionCostBatchRequest.objects.filter(actor=actor, key=key).first()
    if receipt:
        if not constant_time_compare(payload_digest, receipt.payload_digest):
            raise HttpError(409, "幂等键已用于不同请求")
        return receipt.result
    if not isinstance(preview_digest, str) or not constant_time_compare(
        preview["digest"], preview_digest
    ):
        raise HttpError(409, "预览已失效，请重新预览")
    receipt = PositionCostBatchRequest.objects.create(
        actor=actor, key=key, payload_digest=payload_digest
    )
    result = dict(groups=[])
    for position, rows, group in groups:
        try:
            with transaction.atomic():
                item = _persist_group(
                    actor,
                    receipt,
                    position,
                    rows,
                    group,
                    [command for command in commands if command["position_id"] == position.pk],
                    codes,
                    source_reference,
                )
        except (ValueError, DatabaseError):
            # No amounts, backend exception text or partially committed row IDs escape.
            item = dict(
                position_id=position.pk, status="FAILED", error=group["error"] or "WRITE_FAILED"
            )
        result["groups"].append(item)
    receipt.result = result
    receipt.save(update_fields=["result"])
    change_ids = [item["change_id"] for item in result["groups"] if item.get("change_id")]
    if change_ids:
        transaction.on_commit(lambda: _handoff_position_cost_changes(change_ids))
    return result


def apply_position_cost_batch(actor, commands, *, preview_digest, idempotency_key):
    return _apply(actor, commands, preview_digest=preview_digest, idempotency_key=idempotency_key)


def get_position_cost_change(change_id):
    """Internal sensitive read projection; domain caller must authorize before exposure."""
    return position_cost_change_dto(PositionCostChange.objects.get(pk=change_id))


def position_cost_change_dto(row):
    """Raw change projection for a row the caller already loaded and authorized."""
    return dict(
        change_id=str(row.pk),
        position_id=row.position_id,
        company_id=row.company_id,
        actor_id=row.actor_id,
        commands=row.commands,
        before=row.before,
        after=row.after,
        intervals=row.intervals,
        before_version=row.before_version,
        after_version=row.after_version,
        recalculation_status=row.recalculation_status,
        recalculation_generation=row.recalculation_generation,
        recalculation_summary=row.recalculation_summary,
        recalculation_error_code=row.recalculation_error_code,
        created_at=row.created_at.isoformat(),
    )


def position_cost_batch_change_ids(*, actor_id, idempotency_key):
    """Internal recovery cursor; successful groups survive client disconnects/replays."""
    return [
        str(value)
        for value in PositionCostChange.objects.filter(
            request__actor_id=actor_id, request__key=idempotency_key
        )
        .order_by("created_at", "pk")
        .values_list("pk", flat=True)
    ]


def position_cost_finalization_batch(change_ids):
    """Lock one complete durable receipt and return its immutable change projections."""
    ids = list(dict.fromkeys(str(value) for value in change_ids))
    if not ids:
        return []
    rows = list(PositionCostChange.objects.filter(pk__in=ids).values_list("request_id", flat=True))
    if len(rows) != len(ids) or len(set(rows)) != 1:
        raise ValueError("Changes must belong to one complete batch")
    receipt = PositionCostBatchRequest.objects.select_for_update().get(pk=rows[0])
    all_ids = list(receipt.positioncostchange_set.order_by("pk").values_list("pk", flat=True))
    if set(map(str, all_ids)) != set(ids):
        raise ValueError("Changes must include the complete batch")
    return [get_position_cost_change(pk) for pk in all_ids]


def position_cost_changes_pending_finalization(*, limit=100):
    if type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError("Invalid batch limit")
    # Prioritize committed receipts without an annotation ledger. Existing
    # pending reports have their own bounded report recovery path.
    from django.db.models import Subquery

    from modules.annotation.models import PositionCostRecalculation

    finalized = PositionCostRecalculation.objects.filter(kind="COST_CHANGE").values("change_id")
    unfinished = PositionCostChange.objects.filter(
        recalculation_status__in=["PENDING", "RUNNING"]
    ).exclude(pk__in=Subquery(finalized))
    requests = list(
        PositionCostBatchRequest.objects.filter(positioncostchange__in=unfinished)
        .order_by("pk")
        .distinct()
        .values_list("pk", flat=True)[:limit]
    )
    if len(requests) < limit:
        remaining = list(
            PositionCostBatchRequest.objects.filter(
                positioncostchange__recalculation_status__in=["PENDING", "RUNNING"]
            )
            .exclude(pk__in=requests)
            .order_by("pk")
            .distinct()
            .values_list("pk", flat=True)[: limit - len(requests)]
        )
        requests.extend(remaining)
    return [
        list(
            map(
                str,
                PositionCostChange.objects.filter(request_id=pk)
                .order_by("pk")
                .values_list("pk", flat=True),
            )
        )
        for pk in requests
    ]


def set_position_cost_change_recalculation(
    *, change_id, generation, status, summary=None, error_code=""
):
    if status not in {"PENDING", "RUNNING", "SUCCEEDED", "FAILED", "NOT_REQUIRED"}:
        raise ValueError("Invalid recalculation status")
    rows = PositionCostChange.objects.filter(pk=change_id, recalculation_generation=generation)
    if status not in {"SUCCEEDED", "NOT_REQUIRED"}:
        rows = rows.exclude(recalculation_status__in=["SUCCEEDED", "NOT_REQUIRED"])
    changed = rows.update(
        recalculation_status=status,
        recalculation_summary=summary or {},
        recalculation_error_code=error_code,
    )
    return bool(changed)


def _handoff_position_cost_changes(change_ids):
    """A broker or finalization error cannot roll back a committed cost change."""
    import logging

    from modules.annotation import services

    try:
        services.invalidate_position_cost_changes(change_ids=change_ids)
    except Exception:
        logging.getLogger(__name__).warning("Position cost finalization failed")
        try:
            fail_position_cost_finalization(generations={change_id: 1 for change_id in change_ids})
        except Exception:
            logging.getLogger(__name__).warning("Position cost failure status pending")


def fail_position_cost_finalization(*, generations):
    changed = 0
    for change_id, generation in generations.items():
        changed += PositionCostChange.objects.filter(
            pk=change_id,
            recalculation_generation=generation,
            recalculation_status__in=["PENDING", "RUNNING"],
        ).update(recalculation_status="FAILED", recalculation_error_code="FINALIZATION_FAILED")
    return changed


@transaction.atomic
def retry_position_cost_change_recalculation(actor, change_id):
    """Reauthorize current company scope before retrying a persisted change."""
    from django.core.exceptions import PermissionDenied

    from modules.annotation import services as annotation

    from .position_cost_access import authorize

    _, company_id = authorize(
        actor, "payroll.view_position_costs", "payroll.retry_position_cost_recalculation", lock=True
    )
    change = PositionCostChange.objects.select_for_update().filter(pk=change_id).first()
    if change is None or (company_id is not None and change.company_id != company_id):
        raise PermissionDenied
    position = change.position
    if position.company_id != change.company_id or position.company.organization_type != "COMPANY":
        raise PermissionDenied
    if change.recalculation_status not in {"FAILED", "PENDING", "RUNNING"}:
        raise HttpError(409, "该变更无需重试")
    # An interruption after the business commit may leave only the receipt.
    # Finalize its full membership before incrementing this change's generation.
    batch_ids = list(
        map(
            str,
            PositionCostChange.objects.filter(request_id=change.request_id)
            .order_by("pk")
            .values_list("pk", flat=True),
        )
    )
    annotation.invalidate_position_cost_changes(change_ids=batch_ids)
    change.recalculation_generation += 1
    change.recalculation_status = "PENDING"
    change.recalculation_error_code = ""
    change.save(
        update_fields=[
            "recalculation_generation",
            "recalculation_status",
            "recalculation_error_code",
        ]
    )
    annotation.retry_position_cost_recalculation(
        change_id=str(change.pk), generation=change.recalculation_generation
    )
    record_business_operation(
        actor=actor,
        action="position_cost_batch.retried",
        object_type="position_cost_change",
        object_id=change.request_id,
        after={
            "change_id": str(change.pk),
            "position_id": change.position_id,
            "company_id": change.company_id,
            "generation": change.recalculation_generation,
        },
    )
    return {
        "change_id": str(change.pk),
        "status": "PENDING",
        "generation": change.recalculation_generation,
    }
