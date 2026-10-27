import csv
import hashlib
import io
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Context, Decimal
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from ..models import PositionCostVersion
from .position_costs import (
    HEADERS,
    _actor,
    _hourly,
    import_position_cost_csv,
    parse_position_cost_csv,
)


def can_manage_position_costs(actor):
    try:
        _actor(actor)
    except PermissionDenied:
        return False
    return True


def _row(item):
    daily = item.daily_cost
    hourly = _hourly(daily) if daily is not None else None
    return dict(
        id=item.pk,
        position_name=item.position_name,
        effective_month=item.effective_month.strftime("%Y-%m"),
        daily_cost=format(daily, ".2f") if daily is not None else None,
        hourly_cost=str(hourly) if hourly is not None else None,
        hourly_cost_display=str(
            hourly.quantize(Decimal(".01"), rounding=ROUND_HALF_UP, context=Context(prec=28))
        )
        if hourly is not None
        else None,
        status="available" if daily is not None else "missing",
        source_reference=item.source_reference,
    )


def list_position_costs(
    actor, *, mode="current", month=None, search="", position_name=None, offset=0, limit=20
):
    _actor(actor)
    if month is None and mode == "current":
        month = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m")
    try:
        selected = date.fromisoformat(month + "-01") if month else None
    except ValueError as exc:
        raise HttpError(422, "生效月份无效") from exc
    rows = PositionCostVersion.objects.all()
    if position_name is not None:
        rows = rows.filter(position_name=position_name)
    if search:
        rows = rows.filter(position_name__icontains=search)
    if mode == "current":
        ids = (
            rows.filter(effective_month__lte=selected)
            .order_by("position_name", "-effective_month", "-id")
            .distinct("position_name")
            .values("id")
        )
        rows = rows.filter(id__in=ids)
    elif selected:
        rows = rows.filter(effective_month=selected)
    rows = rows.order_by("position_name", "-effective_month", "id")
    return dict(
        items=[_row(row) for row in rows[offset : offset + limit]],
        total=rows.count(),
        offset=offset,
        limit=limit,
        month=month,
        mode=mode,
    )


def _import(actor, content, *, apply, source_reference):
    try:
        return import_position_cost_csv(
            actor=actor, content=content, apply=apply, source_reference=source_reference
        )
    except ValueError as exc:
        if "conflicts" in str(exc):
            raise HttpError(409, "已有同岗位同月份的不同成本") from exc
        raise HttpError(422, "岗位成本数据格式无效") from exc


def create_position_cost(actor, *, position_name, effective_month, daily_cost):
    _actor(actor)
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(HEADERS)
    writer.writerow([effective_month, position_name, daily_cost or "", ""])
    _import(actor, stream.getvalue(), apply=True, source_reference="页面新增")
    return _row(
        PositionCostVersion.objects.get(
            position_name=position_name, effective_month=effective_month + "-01"
        )
    )


def import_position_costs(actor, *, content, apply=False, preview_digest=None):
    _actor(actor)
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    if apply and preview_digest != digest:
        raise HttpError(422, "导入内容已变化，请重新预览")
    result = _import(actor, content, apply=apply, source_reference="页面导入")
    rows = parse_position_cost_csv(content)
    return dict(
        preview=result.preview,
        created_count=result.created_count,
        unchanged_count=result.unchanged_count,
        missing_count=sum(row.daily_cost is None for row in rows),
        total_count=len(rows),
        digest=digest,
    )
