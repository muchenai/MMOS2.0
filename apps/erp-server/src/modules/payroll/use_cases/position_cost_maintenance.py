from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Context, Decimal
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from ninja.errors import HttpError

from modules.iam.services import user_display_names

from ..models import PositionCostChange, PositionCostVersion
from .december_cost_rates import DECEMBER
from .position_cost_access import authorize, authorized_positions, cost_actor, summary_positions
from .position_cost_commands import position_cost_change_dto
from .position_cost_projection import cost_order, cost_response, require_cost_input
from .position_costs import (
    _hourly,
    _import_position_cost_csv,
)


def can_manage_position_costs(actor):
    try:
        return cost_actor(actor).is_superuser
    except PermissionDenied:
        return False


def position_cost_capabilities(actor):
    result = {}
    for action in ("view", "create", "change", "delete", "import"):
        try:
            authorize(actor, "payroll.view_position_costs", f"payroll.{action}_position_costs")
            if action in {"create", "change", "delete", "import"}:
                require_cost_input(
                    actor,
                    ("effective_month",)
                    if action == "delete"
                    else ("effective_month", "daily_cost")
                    if action == "change"
                    else ("position_name", "effective_month", "daily_cost"),
                )
            result[action + "_position_costs"] = True
        except PermissionDenied:
            result[action + "_position_costs"] = False
    try:
        summary_positions(actor)
        result["view_current_position_cost_summary"] = True
    except PermissionDenied:
        result["view_current_position_cost_summary"] = False
    try:
        authorize(actor, "payroll.view_position_costs", "payroll.retry_position_cost_recalculation")
        result["retry_position_cost_recalculation"] = True
    except PermissionDenied:
        result["retry_position_cost_recalculation"] = False
    return result


def _pagination(offset, limit):
    if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页范围无效")


@cost_response("row", page=True, read_only=True)
def position_cost_options(actor, *, search="", position_id=None, offset=0, limit=50):
    _pagination(offset, limit)
    _, _, positions = authorized_positions(actor, position_id=position_id)
    positions = positions.filter(position_name__icontains=search).order_by(*cost_order(actor))
    return dict(
        items=[
            dict(
                id=row.pk,
                position_code=row.position_code,
                position_name=row.position_name,
                company_id=row.company_id,
                # Read-only label for a company the actor is already scoped to.
                company_name=row.company.organization_name if row.company else None,
                status=row.status,
            )
            for row in positions.select_related("company")[offset : offset + limit]
        ],
        total=positions.count(),
        offset=offset,
        limit=limit,
    )


@cost_response("row", page=True, read_only=True)
def current_position_cost_summary(actor, *, offset=0, limit=50):
    _pagination(offset, limit)
    positions = summary_positions(actor).order_by(*cost_order(actor))
    month = datetime.now(ZoneInfo("Asia/Shanghai")).date().replace(day=1)
    page = list(positions[offset : offset + limit])
    daily_costs = _summary_daily_costs(page, month)
    items = []
    for row in page:
        daily_cost = daily_costs.get(row.pk)
        items.append(
            dict(
                position_name=row.position_name,
                month=month.strftime("%Y-%m"),
                daily_cost=format(daily_cost, ".2f") if daily_cost is not None else None,
                hourly_cost=str(_hourly(daily_cost)) if daily_cost is not None else None,
            )
        )
    return dict(items=items, total=positions.count(), offset=offset, limit=limit)


def _summary_daily_costs(positions, month):
    """Resolve one authorized page with the same ID/alias rules as the cost source."""
    aliases = {position.pk: {position.position_name} for position in positions}
    active = PositionCostVersion.objects.filter(deleted_at__isnull=True)
    versions = {}
    for row in (
        active.filter(position_id__in=aliases)
        .order_by("-effective_month")
        .values("position_id", "position_name", "effective_month", "daily_cost")
    ):
        # Future mapped names are aliases too; deleted versions never contribute.
        aliases[row["position_id"]].add(row["position_name"])
        if row["effective_month"] <= month:
            versions.setdefault(row["position_id"], row)
    names = {name for values in aliases.values() for name in values}
    unresolved = {}
    for name, effective_month in (
        active.filter(position__isnull=True, position_name__in=names, effective_month__lte=month)
        .order_by("-effective_month")
        .values_list("position_name", "effective_month")
    ):
        unresolved.setdefault(name, effective_month)
    return {
        position_id: version["daily_cost"]
        for position_id, version in versions.items()
        if not any(
            name in unresolved and unresolved[name] >= version["effective_month"]
            for name in aliases[position_id]
        )
    }


@cost_response("change", page=True, read_only=True)
def list_position_cost_changes(actor, *, position_id=None, offset=0, limit=50):
    _pagination(offset, limit)
    _, company_id, positions = authorized_positions(actor, position_id=position_id)
    changes = PositionCostChange.objects.filter(position_id__in=positions.values("pk"))
    if company_id is not None:
        changes = changes.filter(company_id=company_id)
    changes = changes.order_by("-created_at", "-pk")
    page = list(changes[offset : offset + limit])
    names = user_display_names(row.actor_id for row in page)
    return dict(
        items=[
            {**position_cost_change_dto(row), "actor_name": names[row.actor_id]} for row in page
        ],
        total=changes.count(),
        offset=offset,
        limit=limit,
    )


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
        position_id=getattr(item, "position_id", None),
        version=getattr(item, "version", 1),
        change_kind=getattr(item, "change_kind", "LEGACY"),
        restores_id=getattr(item, "restores_id", None),
    )


@cost_response("row", page=True, read_only=True)
def list_position_costs(
    actor,
    *,
    mode="current",
    month=None,
    search="",
    position_name=None,
    position_id=None,
    offset=0,
    limit=20,
):
    _pagination(offset, limit)
    _, company_id, positions = authorized_positions(actor, position_id=position_id)
    if month is None and mode == "current":
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        month = min(today, DECEMBER - timedelta(days=1)).strftime("%Y-%m")
    try:
        selected = date.fromisoformat(month + "-01") if month else None
    except ValueError as exc:
        raise HttpError(422, "生效月份无效") from exc
    if selected and selected >= DECEMBER:
        raise HttpError(422, "请在分级成本标准中查看该月份")
    rows = PositionCostVersion.objects.filter(deleted_at__isnull=True, effective_month__lt=DECEMBER)
    if company_id is not None or position_id is not None:
        rows = rows.filter(position_id__in=positions.values("pk"))
    if mode == "current":
        eligible = rows.filter(effective_month__lte=selected)
        mapped = (
            eligible.filter(position_id__isnull=False)
            .order_by("position_id", "-effective_month", "-id")
            .distinct("position_id")
            .values("id")
        )
        unmapped = (
            eligible.filter(position_id__isnull=True)
            .order_by("position_name", "-effective_month", "-id")
            .distinct("position_name")
            .values("id")
        )
        rows = rows.filter(Q(id__in=mapped) | Q(id__in=unmapped))
    elif selected:
        rows = rows.filter(effective_month=selected)
    if position_name is not None:
        rows = rows.filter(position_name=position_name)
    if search:
        rows = rows.filter(position_name__icontains=search)
    rows = rows.order_by(*cost_order(actor, timeline=True))
    return dict(
        items=[
            {**_row(row), "is_carried": bool(selected and row.effective_month < selected)}
            for row in rows[offset : offset + limit]
        ],
        total=rows.count(),
        offset=offset,
        limit=limit,
        month=month,
        mode=mode,
    )


def _import(
    actor, content, *, apply, source_reference, preview_digest=None, validate_preview=False
):
    try:
        return _import_position_cost_csv(
            actor=actor,
            content=content,
            apply=apply,
            source_reference=source_reference,
            preview_digest=preview_digest,
            validate_preview=validate_preview,
        )
    except ValueError as exc:
        if "conflicts" in str(exc):
            raise HttpError(409, "已有同岗位同月份的不同成本") from exc
        raise HttpError(422, "岗位成本数据格式无效") from exc


@cost_response("row", page=False)
def create_position_cost(actor, *, position_name, effective_month, daily_cost):
    from uuid import uuid4

    from pydantic import ValidationError

    from ..schemas import PositionCostCommand
    from .position_cost_commands import apply_position_cost_batch, preview_position_cost_batch

    _, _, positions = authorized_positions(
        actor, codes=("payroll.view_position_costs", "payroll.create_position_costs")
    )
    require_cost_input(actor)
    matches = list(positions.filter(position_name=position_name)[:2])
    if len(matches) != 1:
        raise HttpError(422, "岗位名称必须唯一匹配可访问职位")
    position = matches[0]
    try:
        command = PositionCostCommand(
            position_id=position.pk,
            operation="CREATE",
            month=effective_month,
            mode="FORWARD",
            daily_cost=daily_cost,
            expected_version=0,
        ).model_dump()
    except ValidationError:
        raise HttpError(422, "职位成本操作格式无效") from None
    if date.fromisoformat(effective_month + "-01") >= DECEMBER:
        raise HttpError(422, "请在分级成本标准中维护该月份")
    existing = PositionCostVersion.objects.filter(
        position=position, effective_month=effective_month + "-01", deleted_at__isnull=True
    ).first()
    if existing:
        if existing.daily_cost == Decimal(daily_cost):
            return _row(existing)
        raise HttpError(409, "已有同岗位同月份的不同成本")
    commands = [command]
    preview = preview_position_cost_batch(actor, commands)
    result = apply_position_cost_batch(
        actor, commands, preview_digest=preview["digest"], idempotency_key=uuid4()
    )
    if result["groups"][0]["status"] != "APPLIED":
        raise HttpError(409, "职位成本无法创建，请重新预览")
    return _row(
        PositionCostVersion.objects.get(
            position=position, effective_month=effective_month + "-01", deleted_at__isnull=True
        )
    )
