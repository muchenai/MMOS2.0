"""Authorized local maintenance with optimistic concurrency and source lineage."""

from datetime import date
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from ninja.errors import HttpError

from modules.annotation.models import ProjectOutputConfiguration
from modules.annotation.models.operating_sources import (
    OperatingCustomerMonthDays,
    OperatingExternalRate,
)
from modules.annotation.pricing import PricingMethod
from modules.audit.services import record_business_operation

from .aggregation import EXTERNAL_TYPES

NEW_COST_PRICING_METHODS = (PricingMethod.PIECEWORK, PricingMethod.HOURLY)


def source_amount(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise HttpError(422, "必须填写有限非负数字，最多6位小数") from None
    if (
        not amount.is_finite()
        or amount < 0
        or amount >= Decimal("1e18")
        or amount.as_tuple().exponent < -6
    ):
        raise HttpError(422, "必须填写有限非负数字，最多6位小数")
    return amount


def validate_month_days(month, days):
    if not isinstance(month, date) or month.day != 1 or days <= 0:
        raise HttpError(422, "月份必须为月首，客户要求天数必须大于0")


def _project(actor, project_id, write=False):
    from .access import require_source_project

    return require_source_project(actor, project_id, write=write)


def _save(model, *, actor, project, lookup, values, version, kind):
    row = model.objects.select_for_update().filter(project=project, **lookup).first()
    if row is None:
        if version not in (None, 0):
            raise HttpError(409, "来源版本已变化，请刷新")
        row = model(project=project, **lookup, **values, updated_by=actor)
    else:
        if version != row.version:
            raise HttpError(409, "来源版本已变化，请刷新")
        for key, value in values.items():
            setattr(row, key, value)
        row.version += 1
        row.updated_by = actor
    row.save()
    record_business_operation(
        actor=actor,
        action="operating_source.saved",
        object_type="operating_source",
        object_id=row.pk,
        after={"project_id": project.pk, "kind": kind, "version": row.version},
    )
    from modules.annotation import services

    services.invalidate_operating_sources(project.pk)
    return row


@transaction.atomic
def save_external_rate(
    actor, project_id, *, person_type, pricing_method, effective_from, unit_rate, version=None
):
    project = _project(actor, project_id, True)
    # Serialize absent-key creation as well as updates.
    type(project).objects.select_for_update().get(pk=project.pk)
    if person_type not in EXTERNAL_TYPES or pricing_method not in tuple(PricingMethod):
        raise HttpError(422, "人员类型或计价方式不在冻结公式范围内")
    lookup = {
        "person_type": person_type,
        "pricing_method": pricing_method,
        "effective_from": effective_from,
    }
    existing = OperatingExternalRate.objects.filter(project=project, **lookup).first()
    if existing is None:
        if pricing_method not in NEW_COST_PRICING_METHODS:
            raise HttpError(422, "新成本费率仅支持计件或包时；历史费率只能修改原记录金额")
        conflicts = Q(person_type=person_type)
        # Scheme one also selects the legacy piece alias. Equal piece bases
        # remain valid because the exact category wins during rate selection.
        if person_type == "方案一" and pricing_method != PricingMethod.PIECEWORK:
            conflicts |= Q(person_type="台湾晶赞", pricing_method=PricingMethod.PIECEWORK)
        elif person_type == "台湾晶赞" and pricing_method == PricingMethod.PIECEWORK:
            conflicts |= Q(person_type="方案一") & ~Q(pricing_method=PricingMethod.PIECEWORK)
        if OperatingExternalRate.objects.filter(
            conflicts, project=project, effective_from=effective_from
        ).exists():
            raise HttpError(
                409, "该人员类型在同一生效日期已有成本方式，请修改原记录或选择新的生效日期"
            )
    return _save(
        OperatingExternalRate,
        actor=actor,
        project=project,
        lookup=lookup,
        values={"unit_rate": source_amount(unit_rate)},
        version=version,
        kind="external_rate",
    )


@transaction.atomic
def save_month_days(actor, project_id, *, month, required_days, version=None):
    project = _project(actor, project_id, True)
    type(project).objects.select_for_update().get(pk=project.pk)
    days = source_amount(required_days)
    validate_month_days(month, days)
    return _save(
        OperatingCustomerMonthDays,
        actor=actor,
        project=project,
        lookup={"month": month},
        values={"required_days": days},
        version=version,
        kind="monthly_days",
    )


def list_operating_sources(actor, project_id):
    from .access import require_source_permission
    from .sources import _quote

    project = _project(actor, project_id)
    config = ProjectOutputConfiguration.objects.filter(project=project).first()
    quote, _ = _quote(project)
    try:
        require_source_permission(actor)
        can_manage = True
    except PermissionDenied:
        can_manage = False
    return {
        "can_manage": can_manage,
        "project_code": project.project_code,
        "project_name": project.project_name,
        "approved_quote": {
            "id": quote.pk,
            "pricing_method": quote.pricing_method,
            "unit_price": quote.unit_price,
        }
        if quote
        else None,
        "person_types": sorted(EXTERNAL_TYPES),
        "pricing_methods": [item.value for item in NEW_COST_PRICING_METHODS],
        "rates": list(
            OperatingExternalRate.objects.filter(project=project).order_by(
                "person_type", "pricing_method", "-effective_from"
            )
        ),
        "monthly_days": list(
            OperatingCustomerMonthDays.objects.filter(project=project).order_by("-month")
        ),
        "logical_source_id": config.logical_source_id if config else None,
        "source_version": config.version if config else None,
        "present_columns": config.present_columns if config else [],
    }


def operating_source_options(actor):
    from modules.organization.services import operating_calendar_companies

    from .access import require_source_permission, visible_operating_projects

    require_source_permission(actor)
    return {
        "projects": [
            {"id": row.pk, "label": row.project_name}
            for row in visible_operating_projects(actor).order_by("project_id")
        ],
        "companies": operating_calendar_companies(actor),
        "person_types": sorted(EXTERNAL_TYPES),
        "pricing_methods": [item.value for item in NEW_COST_PRICING_METHODS],
    }
