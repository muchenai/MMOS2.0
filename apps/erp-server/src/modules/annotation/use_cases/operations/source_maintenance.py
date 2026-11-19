"""Authorized local maintenance with optimistic concurrency and source lineage."""

from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from ninja.errors import HttpError

from modules.annotation.models import ProjectOutputConfiguration
from modules.annotation.models.operating_sources import (
    OperatingCustomerMonthDays,
    OperatingExternalRate,
)
from modules.annotation.pricing import PricingMethod
from modules.audit.services import record_business_operation

from ..output_person_type_registry import billing_type_options

EXTERNAL_COST_METHODS = (PricingMethod.HOURLY.value, PricingMethod.PIECEWORK.value)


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


def _project(actor, project_id, write=False, *, operation=None):
    from .access import require_source_project

    return require_source_project(actor, project_id, write=write, operation=operation)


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
    actor,
    project_id,
    *,
    person_type,
    pricing_method,
    effective_from,
    unit_rate,
    work_stage="PRODUCTION",
    version=None,
):
    project = _project(actor, project_id, True, operation="rates")
    # Serialize absent-key creation as well as updates.
    type(project).objects.select_for_update().get(pk=project.pk)
    if pricing_method not in tuple(PricingMethod):
        raise HttpError(422, "人员类型或计价方式不在冻结公式范围内")
    if work_stage not in OperatingExternalRate.WorkStage.values:
        raise HttpError(422, "工作阶段必须为试标或生产")
    lookup = {
        "person_type": person_type,
        "work_stage": work_stage,
        "effective_from": effective_from,
    }
    peers = OperatingExternalRate.objects.filter(project=project, **lookup)
    existing = peers.filter(pricing_method=pricing_method).exists()
    options = {item["value"]: item for item in billing_type_options()}
    if not existing and (person_type not in options or not options[person_type]["enabled"]):
        raise HttpError(422, "新费率必须选择已启用的产出人员类型")
    if not existing and pricing_method not in EXTERNAL_COST_METHODS:
        raise HttpError(422, "新建外包费率仅支持包时或计件；历史包天、包月仅可修改已有费率")
    if peers.exclude(pricing_method=pricing_method).exists():
        raise HttpError(
            409, "同一人员类型、工作阶段和生效日期存在多种成本方式，请新增更晚生效日期的费率"
        )
    return _save(
        OperatingExternalRate,
        actor=actor,
        project=project,
        lookup={**lookup, "pricing_method": pricing_method},
        values={"unit_rate": source_amount(unit_rate)},
        version=version,
        kind="external_rate",
    )


@transaction.atomic
def save_month_days(actor, project_id, *, month, required_days, version=None):
    project = _project(actor, project_id, True, operation="month_days")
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
    from .access import _denied, authorization, source_operation_capabilities
    from .sources import _quote

    project = _project(actor, project_id)
    config = ProjectOutputConfiguration.objects.filter(project=project).first()
    quote, _ = _quote(project)
    auth = authorization(actor)
    capabilities = source_operation_capabilities(auth)
    from .amount_access import standing_amount_permissions

    amounts = standing_amount_permissions(project, auth)
    # Configuration operators retain the data they are explicitly allowed to maintain.
    amounts["cost"] = amounts["cost"] or capabilities["can_manage_external_rates"]
    options = billing_type_options()
    return {
        "amount_permissions": amounts,
        "can_manage": capabilities["can_manage_external_rates"]
        or capabilities["can_manage_month_days"],
        "can_manage_external_rates": capabilities["can_manage_external_rates"],
        "can_manage_month_days": capabilities["can_manage_month_days"],
        "project_code": project.project_code,
        "project_name": project.project_name,
        "pricing_method": quote.pricing_method if quote else None,
        "approved_quote": {
            "id": quote.pk,
            "pricing_method": quote.pricing_method,
            "unit_price": quote.unit_price,
        }
        if quote and amounts["value"] and not _denied(auth, "view_quotation", project.pm_id)
        else None,
        "person_types": [item["value"] for item in options],
        "person_type_options": options,
        "pricing_methods": list(EXTERNAL_COST_METHODS),
        "work_stages": OperatingExternalRate.WorkStage.values,
        "rates": list(
            OperatingExternalRate.objects.filter(project=project).order_by(
                "person_type", "work_stage", "-effective_from", "pricing_method"
            )
        )
        if amounts["cost"]
        else [],
        "monthly_days": list(
            OperatingCustomerMonthDays.objects.filter(project=project).order_by("-month")
        ),
        "logical_source_id": config.logical_source_id if config else None,
        "source_version": config.version if config else None,
        "present_columns": config.present_columns if config else [],
    }


def operating_source_options(actor):
    from modules.organization.services import operating_calendar_companies

    from .access import (
        authorization,
        require_source_permission,
        source_operation_capabilities,
        visible_operating_projects,
    )

    require_source_permission(actor)
    capabilities = source_operation_capabilities(authorization(actor))
    options = billing_type_options()
    return {
        "projects": [
            {"id": row.pk, "label": row.project_name}
            for row in visible_operating_projects(actor).order_by("project_id")
        ]
        if capabilities["can_manage_external_rates"] or capabilities["can_manage_month_days"]
        else [],
        "companies": operating_calendar_companies(actor)
        if capabilities["can_manage_calendar"]
        else [],
        "person_types": [item["value"] for item in options],
        "person_type_options": options,
        "pricing_methods": list(EXTERNAL_COST_METHODS),
        "work_stages": OperatingExternalRate.WorkStage.values,
    }
