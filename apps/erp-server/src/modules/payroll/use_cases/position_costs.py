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

from modules.audit.services import record_business_operation
from modules.iam.models import User

from ..models import PositionCostVersion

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


@dataclass(frozen=True)
class PositionCostResult:
    status: Literal["available", "missing"]
    reason: Literal["no_standard", "missing_standard"] | None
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


@transaction.atomic
def import_position_cost_csv(*, actor, content: str, apply=False, source_reference=""):
    actor = _actor(actor, lock=apply)
    if len(source_reference) > 255:
        raise ValueError("Source reference is too long")
    rows = parse_position_cost_csv(content)
    if apply:
        # Serialize this small administrative append stream, including absent keys.
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [7163820051])
    existing = {
        (item.position_name, item.effective_month): item.daily_cost
        for item in PositionCostVersion.objects.filter(
            position_name__in={r.position_name for r in rows},
            effective_month__in={r.effective_month for r in rows},
        )
    }
    new, unchanged = [], 0
    for row in rows:
        key = (row.position_name, row.effective_month)
        if key in existing:
            if existing[key] != row.daily_cost:
                raise ValueError("Existing position cost version conflicts; import cancelled")
            unchanged += 1
        else:
            new.append(
                PositionCostVersion(
                    position_name=row.position_name,
                    effective_month=row.effective_month,
                    daily_cost=row.daily_cost,
                    source_reference=source_reference,
                )
            )
    if apply and new:
        PositionCostVersion.objects.bulk_create(new)
        from modules.annotation.services import invalidate_operating_sources

        invalidate_operating_sources()
        record_business_operation(
            actor=actor,
            action="position_cost_import.applied",
            object_type="position_cost_import",
            object_id=new[0].pk,
            after={
                "created_count": len(new),
                "unchanged_count": unchanged,
                "digest": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            },
        )
    return PositionCostImportResult(not apply, len(new), unchanged)


def _hourly(daily_cost: Decimal) -> Decimal:
    # 18,2 / 8 needs at most 21 significant digits; never inherit caller traps.
    with localcontext(Context(prec=28)):
        return daily_cost / 8


def resolve_position_cost(*, position_name: str, business_month: date) -> PositionCostResult:
    """Internal calculation only: caller must enforce its own user/project scope."""
    month = business_month.replace(day=1)
    version = (
        PositionCostVersion.objects.filter(position_name=position_name, effective_month__lte=month)
        .order_by("-effective_month")
        .first()
    )
    if version is None:
        return PositionCostResult("missing", "no_standard", None, None, None)
    if version.daily_cost is None:
        return PositionCostResult(
            "missing", "missing_standard", version.effective_month, None, None
        )
    return PositionCostResult(
        "available", None, version.effective_month, version.daily_cost, _hourly(version.daily_cost)
    )
