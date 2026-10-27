"""Authorized local maintenance with optimistic concurrency and source lineage."""

from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from ninja.errors import HttpError

from modules.annotation.models import ProjectOutputConfiguration
from modules.annotation.models.operating_sources import (
    OperatingCustomerMonthDays,
    OperatingExternalRate,
    OperatingSourceMapping,
)
from modules.annotation.pricing import PricingMethod
from modules.audit.services import record_business_operation

from .aggregation import EXTERNAL_TYPES

NORMALIZED_QUANTITY_FIELDS = frozenset(
    {
        "effective_quantity",
        "output_quantity",
        "inspected_quantity",
        "target_quantity",
        "rework_quantity",
    }
)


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
    return _save(
        OperatingExternalRate,
        actor=actor,
        project=project,
        lookup={
            "person_type": person_type,
            "pricing_method": pricing_method,
            "effective_from": effective_from,
        },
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


def _validate_mapping(field, *, numeric):
    if not field:
        return
    if field.startswith("normalized:") and numeric and field[11:] in NORMALIZED_QUANTITY_FIELDS:
        return
    from modules.integration.services import OUTPUT_COLUMNS

    if field.startswith("raw:") and field[4:] in OUTPUT_COLUMNS:
        return
    raise HttpError(422, "请选择明确的产出字段；原始列须使用raw:前缀")


@transaction.atomic
def save_source_mapping(
    actor,
    project_id,
    *,
    logical_source_id,
    source_version,
    quantity_unit="",
    qc_passed_field="",
    external_person_type_field="",
    calendar_company_id=None,
    version=None,
):
    project = _project(actor, project_id, True)
    type(project).objects.select_for_update().get(pk=project.pk)
    config = ProjectOutputConfiguration.objects.select_for_update().filter(project=project).first()
    if (
        not config
        or config.logical_source_id != logical_source_id
        or config.version != source_version
    ):
        raise HttpError(409, "产出来源已变化，请重新确认字段映射")
    if quantity_unit not in {"", "件", "小时", "人天", "人月"}:
        raise HttpError(422, "产出参考量单位不合法")
    _validate_mapping(qc_passed_field, numeric=True)
    _validate_mapping(external_person_type_field, numeric=False)
    if calendar_company_id is not None:
        from modules.organization.services import require_calendar_company

        require_calendar_company(calendar_company_id)
    return _save(
        OperatingSourceMapping,
        actor=actor,
        project=project,
        lookup={},
        values={
            "logical_source_id": logical_source_id,
            "source_version": source_version,
            "quantity_unit": quantity_unit,
            "qc_passed_field": qc_passed_field,
            "external_person_type_field": external_person_type_field,
            "calendar_company_id": calendar_company_id,
        },
        version=version,
        kind="source_mapping",
    )


def list_operating_sources(actor, project_id):
    project = _project(actor, project_id)
    config = ProjectOutputConfiguration.objects.filter(project=project).first()
    return {
        "rates": list(
            OperatingExternalRate.objects.filter(project=project).order_by(
                "person_type", "pricing_method", "-effective_from"
            )
        ),
        "monthly_days": list(
            OperatingCustomerMonthDays.objects.filter(project=project).order_by("-month")
        ),
        "mapping": OperatingSourceMapping.objects.filter(project=project).first(),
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
        "pricing_methods": [item.value for item in PricingMethod],
        "normalized_quantity_fields": sorted(NORMALIZED_QUANTITY_FIELDS),
        "quantity_units": ["件", "小时", "人天", "人月"],
        "raw_quantity_fields": [
            "质检通过量",
            "有效产出量",
            "产出量",
            "被抽检量",
            "返修量",
            "目标产量",
        ],
        "external_type_fields": ["外部人员类型", "人员类型"],
    }
