"""Administrative ingestion and internal calculation source; no project scope API."""

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Context, Decimal, InvalidOperation, localcontext
from typing import Literal

from django.core.exceptions import PermissionDenied
from django.db import connection, transaction

from modules.iam.models import User
from modules.organization.models import Position

from ..models import PositionCostVersion
from .december_cost_rates import DECEMBER

HEADERS = ("生效月份", "岗位名称", "日成本（元/人天）", "小时成本展示值（元/小时）")


@dataclass(frozen=True)
class PositionCostInput:
    position_name: str
    effective_month: date
    daily_cost: Decimal | None


@dataclass(frozen=True)
class PositionCostImportResult:
    preview: bool
    created_count: int
    unchanged_count: int
    digest: str = ""


@dataclass(frozen=True)
class PositionCostResult:
    status: Literal["available", "missing"]
    reason: (
        Literal[
            "no_standard",
            "missing_standard",
            "mapping_required",
            "position_company_missing",
            "position_company_mismatch",
        ]
        | None
    )
    effective_month: date | None
    daily_cost: Decimal | None
    hourly_cost: Decimal | None


def _decimal(value, *, places, limit):
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("Invalid cost number") from exc
    if not number.is_finite() or number < 0 or number >= limit:
        raise ValueError("Cost number outside storage range")
    if number.as_tuple().exponent < -places:
        raise ValueError("Cost number has excess decimal places")
    return number


def parse_position_cost_csv(content: str) -> tuple[PositionCostInput, ...]:
    reader = csv.DictReader(io.StringIO(content.removeprefix("\ufeff")), strict=True)
    result, keys = [], set()
    try:
        if reader.fieldnames != list(HEADERS):
            raise ValueError("Unexpected position cost CSV columns")
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError("Invalid CSV row shape")
            month, name, daily, hourly = (row[key] for key in HEADERS)
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", month):
                raise ValueError("Effective month must be YYYY-MM")
            try:
                effective_month = date.fromisoformat(month + "-01")
            except ValueError as exc:
                raise ValueError("Invalid effective month") from exc
            if not name.strip() or len(name) > 128:
                raise ValueError("Invalid position name")
            key = (name, effective_month)
            if key in keys:
                raise ValueError("Duplicate position and month")
            keys.add(key)
            cost = (
                _decimal(daily.strip(), places=2, limit=Decimal("1e16")) if daily.strip() else None
            )
            if hourly.strip():
                display = _decimal(hourly.strip(), places=2, limit=Decimal("1e16"))
                with localcontext(Context(prec=28)):
                    if cost is not None and display != _hourly(cost).quantize(
                        Decimal(".01"), rounding=ROUND_HALF_UP
                    ):
                        raise ValueError("Hourly display does not match daily cost")
            result.append(PositionCostInput(name, effective_month, cost))
    except csv.Error as exc:
        raise ValueError("Invalid position cost CSV") from exc
    if not result:
        raise ValueError("Empty position cost CSV")
    return tuple(result)


def _actor(actor, *, lock=False):
    # Re-read current authorization; never trust flags cached on the supplied instance.
    query = User.objects.select_for_update(of=("self",)) if lock else User.objects
    user = query.filter(
        pk=getattr(actor, "pk", None),
        is_active=True,
        is_superuser=True,
        is_integration_principal=False,
        integration_authorities__isnull=True,
    ).first()
    if not user:
        raise PermissionDenied
    return user


def import_position_cost_csv(
    *, actor, content: str, apply=False, source_reference="", preview_digest=None
):
    return _import_position_cost_csv(
        actor=actor,
        content=content,
        apply=apply,
        source_reference=source_reference,
        preview_digest=preview_digest,
    )


@transaction.atomic
def _import_position_cost_csv(
    *,
    actor,
    content: str,
    apply=False,
    source_reference="",
    preview_digest=None,
    validate_preview=False,
):
    from uuid import NAMESPACE_URL, uuid5

    from django.utils.crypto import constant_time_compare

    from ..models import PositionCostBatchRequest
    from .position_cost_access import authorize, authorized_positions
    from .position_cost_commands import _apply, _normalize, _prepare, _signed

    actor, company_id = authorize(
        actor, "payroll.view_position_costs", "payroll.import_position_costs", lock=apply
    )
    from .position_cost_projection import require_cost_input

    require_cost_input(actor)
    if len(source_reference) > 255:
        raise ValueError("Source reference is too long")
    rows = parse_position_cost_csv(content)
    if any(row.effective_month >= DECEMBER for row in rows):
        raise ValueError("Use grade costs for December 2026 and later")
    if len(rows) > 300:
        raise ValueError("Import exceeds batch limit")
    if apply:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [7163820051])
    _, _, positions = authorized_positions(
        actor, codes=("payroll.view_position_costs", "payroll.import_position_costs")
    )
    candidates = list(
        positions.filter(position_name__in={row.position_name for row in rows}).order_by("pk")
    )
    names = {}
    for position in candidates:
        names.setdefault(position.position_name, []).append(position)
    commands, unchanged, state = [], 0, []
    for row in rows:
        matches = names.get(row.position_name, [])
        if len(matches) != 1:
            raise ValueError("Position name must resolve to one scoped position")
        position = matches[0]
        existing = PositionCostVersion.objects.filter(
            position=position, effective_month=row.effective_month, deleted_at__isnull=True
        ).first()
        state.append(
            [
                position.pk,
                row.effective_month.isoformat(),
                existing.pk if existing else None,
                existing.version if existing else None,
            ]
        )
        if existing:
            if existing.daily_cost != row.daily_cost:
                raise ValueError("Existing position cost version conflicts; import cancelled")
            unchanged += 1
        else:
            commands.append(
                dict(
                    position_id=position.pk,
                    operation="CREATE",
                    month=row.effective_month.strftime("%Y-%m"),
                    mode="FORWARD",
                    daily_cost=format(row.daily_cost, ".2f")
                    if row.daily_cost is not None
                    else None,
                    expected_version=0,
                )
            )
    normalized = _normalize(commands, historical_import=True) if commands else []
    preview = (
        _prepare(actor, normalized, historical_import=True, source_reference=source_reference)[3]
        if normalized
        else None
    )
    digest = _signed(
        dict(
            actor_id=actor.pk,
            company_id=company_id,
            content=hashlib.sha256(content.encode("utf-8")).hexdigest(),
            source_reference=source_reference,
            state=state,
            preview=preview["digest"] if preview else None,
        )
    )
    request_key = uuid5(
        NAMESPACE_URL,
        source_reference
        + "\0"
        + hashlib.sha256(content.encode("utf-8")).hexdigest()
        + "\0"
        + (preview_digest or digest),
    )
    if (
        (apply or validate_preview)
        and preview_digest is not None
        and not constant_time_compare(preview_digest, digest)
    ):
        receipt = PositionCostBatchRequest.objects.filter(actor=actor, key=request_key).first()
        recorded = receipt.result.get("import_preview_digest", "") if receipt else ""
        if normalized or not constant_time_compare(preview_digest, recorded):
            raise ValueError("Import preview is stale")
    if apply and normalized:
        result = _apply(
            actor,
            normalized,
            preview_digest=preview["digest"],
            idempotency_key=request_key,
            historical_import=True,
            source_reference=source_reference,
        )
        if any(group["status"] != "APPLIED" for group in result["groups"]):
            raise ValueError("Import group failed; import cancelled")
        receipt = PositionCostBatchRequest.objects.get(actor=actor, key=request_key)
        receipt.result = {**receipt.result, "import_preview_digest": digest}
        receipt.save(update_fields=["result"])
    return PositionCostImportResult(not apply, len(commands), unchanged, digest)


def _hourly(daily_cost: Decimal) -> Decimal:
    # 18,2 / 8 needs at most 21 significant digits; never inherit caller traps.
    with localcontext(Context(prec=28)):
        return daily_cost / 8


def resolve_position_cost(
    *,
    business_month: date,
    position_id: int,
    company_id: int | None = None,
) -> PositionCostResult:
    """Internal calculation source; position identity never falls back to a name.

    Callers enforce authorization and supply the person's company.
    """
    if position_id is None:
        raise ValueError("Position identity is required")
    month = business_month.replace(day=1)
    active = PositionCostVersion.objects.filter(deleted_at__isnull=True)
    position = Position.objects.select_related("company").filter(pk=position_id).first()
    if position is None:
        return PositionCostResult("missing", "mapping_required", None, None, None)
    if position.company_id is None:
        return PositionCostResult("missing", "position_company_missing", None, None, None)
    if position.company_id != company_id or position.company.organization_type != "COMPANY":
        return PositionCostResult("missing", "position_company_mismatch", None, None, None)
    mapped = active.filter(position_id=position_id)
    version = mapped.filter(effective_month__lte=month).order_by("-effective_month").first()
    # Imported snapshot names remain aliases when a real position is renamed.
    aliases = set(mapped.values_list("position_name", flat=True)) | {position.position_name}
    unresolved = active.filter(
        position__isnull=True, position_name__in=aliases, effective_month__lte=month
    )
    if version is not None:
        unresolved = unresolved.filter(effective_month__gte=version.effective_month)
    if unresolved.exists():
        return PositionCostResult("missing", "mapping_required", None, None, None)
    if version is None:
        return PositionCostResult("missing", "no_standard", None, None, None)
    if version.daily_cost is None:
        return PositionCostResult(
            "missing", "missing_standard", version.effective_month, None, None
        )
    return PositionCostResult(
        "available", None, version.effective_month, version.daily_cost, _hourly(version.daily_cost)
    )


def resolve_position_costs(keys) -> dict[tuple[int, int | None, date], PositionCostResult]:
    """Batch-resolve (position_id, company_id, business_month) keys in constant SQL queries."""
    normalized = []
    for position_id, company_id, business_month in keys:
        if position_id is None:
            raise ValueError("Position identity is required")
        normalized.append((position_id, company_id, business_month.replace(day=1)))
    unique_keys = list(dict.fromkeys(normalized))
    if not unique_keys:
        return {}
    position_ids = {position_id for position_id, _, _ in unique_keys}
    positions = {
        row.pk: row
        for row in Position.objects.select_related("company").filter(pk__in=position_ids)
    }
    valid_position_ids = set()
    results = {}
    pending_keys = []
    for key in unique_keys:
        position_id, company_id, _ = key
        position = positions.get(position_id)
        if position is None:
            results[key] = PositionCostResult("missing", "mapping_required", None, None, None)
        elif position.company_id is None:
            results[key] = PositionCostResult(
                "missing", "position_company_missing", None, None, None
            )
        elif position.company_id != company_id or position.company.organization_type != "COMPANY":
            results[key] = PositionCostResult(
                "missing", "position_company_mismatch", None, None, None
            )
        else:
            valid_position_ids.add(position_id)
            pending_keys.append(key)
    if not pending_keys:
        return results
    active = PositionCostVersion.objects.filter(deleted_at__isnull=True)
    mapped_by_pos = {}
    aliases_by_pos = {pid: {positions[pid].position_name} for pid in valid_position_ids}
    for row in active.filter(position_id__in=valid_position_ids).order_by("-effective_month"):
        mapped_by_pos.setdefault(row.position_id, []).append(row)
        aliases_by_pos[row.position_id].add(row.position_name)
    all_aliases = {alias for aliases in aliases_by_pos.values() for alias in aliases}
    max_month = max(month for _, _, month in pending_keys)
    unresolved_by_name = {}
    if all_aliases:
        for name, eff_month in active.filter(
            position__isnull=True,
            position_name__in=all_aliases,
            effective_month__lte=max_month,
        ).values_list("position_name", "effective_month"):
            unresolved_by_name.setdefault(name, []).append(eff_month)
    for key in pending_keys:
        position_id, _, month = key
        version = next(
            (row for row in mapped_by_pos.get(position_id, ()) if row.effective_month <= month),
            None,
        )
        lower = version.effective_month if version is not None else None
        has_unresolved = any(
            eff_month <= month and (lower is None or eff_month >= lower)
            for alias in aliases_by_pos[position_id]
            for eff_month in unresolved_by_name.get(alias, ())
        )
        if has_unresolved:
            results[key] = PositionCostResult("missing", "mapping_required", None, None, None)
        elif version is None:
            results[key] = PositionCostResult("missing", "no_standard", None, None, None)
        elif version.daily_cost is None:
            results[key] = PositionCostResult(
                "missing", "missing_standard", version.effective_month, None, None
            )
        else:
            results[key] = PositionCostResult(
                "available",
                None,
                version.effective_month,
                version.daily_cost,
                _hourly(version.daily_cost),
            )
    return results
