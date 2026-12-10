"""Phase 3 CLI adapter for Payroll cost-grade rates and position-cost management."""

from __future__ import annotations

import uuid
from uuid import UUID

from django.db import transaction
from ninja.errors import HttpError
from pydantic import Field

from erp_server.business import NonEmpty, StrictSchema
from erp_server.cli_helpers import (
    facts_digest,
    paged_output,
    read_spec,
    strict_input_from,
    upload_spec,
    with_pagination,
    write_spec,
)
from erp_server.command_contracts import OperationSpec, SensitivePreview
from modules.organization.services import lock_structure_mutation

from .schemas import (
    CostGradeRates,
    CostGradeRateUpdate,
    PositionCostBatchApply,
    PositionCostBatchPreview,
    PositionCostBatchPreviewOut,
    PositionCostBatchResult,
    PositionCostChangesOut,
    PositionCostChangesQuery,
    PositionCostCreate,
    PositionCostImport,
    PositionCostImportArchivePage,
    PositionCostImportArchiveQuery,
    PositionCostImportFileOut,
    PositionCostImportOut,
    PositionCostOptionsOut,
    PositionCostOptionsQuery,
    PositionCostPage,
    PositionCostQuery,
    PositionCostRetryOut,
    PositionCostRow,
    PositionCostSummaryOut,
    PositionCostSummaryQuery,
)

_PREFIX = "/api/v1/payroll/"
_PAYROLL_UUID_NS = uuid.UUID("c2d8a4b2-5e39-4a8e-9b7a-7d98e6a31024")


def _derived_uuid(command_id: str, actor_id: int, key: str) -> UUID:
    return uuid.uuid5(_PAYROLL_UUID_NS, f"{command_id}:{actor_id}:{key}")


# ---------------------------------------------------------------------------
# Strict Input Schemas
# ---------------------------------------------------------------------------


class CostGradeRatesListInput(StrictSchema):
    month: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}$")


class PositionCostChangeRetryInput(StrictSchema):
    change_id: UUID


class PositionCostImportUploadInput(StrictSchema):
    file: NonEmpty = Field(max_length=500)


CostGradeRateUpdateCliInput = strict_input_from(
    "CliCostGradeRateUpdateInput",
    CostGradeRateUpdate,
    extra_fields={"label": (NonEmpty, Field(max_length=32))},
)
PositionCostBatchApplyCliInput = strict_input_from(
    "CliPositionCostBatchApplyInput",
    PositionCostBatchApply,
    exclude=("idempotency_key",),
)


# ---------------------------------------------------------------------------
# Operation Specs (13 commands = 100% of /api/v1/payroll/*)
# ---------------------------------------------------------------------------

_READ_SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "payroll.cost-grade-rates.list",
        "payroll:cost-rate:read",
        CostGradeRatesListInput,
        CostGradeRates,
        f"GET {_PREFIX}cost-grade-rates",
        domain="payroll",
        group="payroll",
        title_zh="全局分级成本标准列表",
    ),
    read_spec(
        "payroll.position-cost.list",
        "payroll:position-cost:read",
        PositionCostQuery,
        paged_output(PositionCostPage),
        f"GET {_PREFIX}position-costs",
        domain="payroll",
        group="payroll",
        title_zh="岗位成本列表",
    ),
    read_spec(
        "payroll.position-cost.options",
        "payroll:position-cost:read",
        PositionCostOptionsQuery,
        paged_output(PositionCostOptionsOut),
        f"GET {_PREFIX}position-costs/options",
        domain="payroll",
        group="payroll",
        title_zh="岗位成本可选岗位列表",
    ),
    read_spec(
        "payroll.position-cost.summary",
        "payroll:position-cost:read",
        PositionCostSummaryQuery,
        paged_output(PositionCostSummaryOut),
        f"GET {_PREFIX}position-costs/summary/current",
        domain="payroll",
        group="payroll",
        title_zh="当前生效岗位成本汇总",
    ),
    read_spec(
        "payroll.position-cost.changes",
        "payroll:position-cost:read",
        PositionCostChangesQuery,
        paged_output(PositionCostChangesOut),
        f"GET {_PREFIX}position-costs/changes",
        domain="payroll",
        group="payroll",
        title_zh="岗位成本变更历史与重算状态",
    ),
    read_spec(
        "payroll.position-cost.import.archives",
        "payroll:position-cost:read",
        PositionCostImportArchiveQuery,
        paged_output(PositionCostImportArchivePage),
        f"GET {_PREFIX}position-costs/import/archives",
        domain="payroll",
        group="payroll",
        title_zh="岗位成本导入归档列表",
    ),
    read_spec(
        "payroll.position-cost.batch.preview",
        "payroll:position-cost:read",
        PositionCostBatchPreview,
        PositionCostBatchPreviewOut,
        f"POST {_PREFIX}position-costs/batch/preview",
        domain="payroll",
        group="payroll",
        title_zh="预览岗位成本批量变更",
    ),
)

_UPLOAD_SPECS: tuple[OperationSpec, ...] = (
    upload_spec(
        "payroll.position-cost.import.upload",
        "payroll:position-cost:write",
        PositionCostImportUploadInput,
        PositionCostImportFileOut,
        f"POST {_PREFIX}position-costs/import/file",
        domain="payroll",
        group="payroll",
        title_zh="上传岗位成本导入源文件",
        file_field="file",
        max_bytes=10_000_000,
    ),
)

_WRITE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "payroll.position-cost.changes.retry",
        "payroll:position-cost:write",
        PositionCostChangeRetryInput,
        PositionCostRetryOut,
        f"POST {_PREFIX}position-costs/changes/{{change_id}}/retry",
        domain="payroll",
        group="payroll",
        title_zh="重试岗位成本变更经营重算",
    ),
)

_SENSITIVE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "payroll.cost-grade-rates.update",
        "payroll:cost-rate:write",
        CostGradeRateUpdateCliInput,
        CostGradeRates,
        f"PUT {_PREFIX}cost-grade-rates/{{label}}",
        domain="payroll",
        group="payroll",
        title_zh="调整全局分级成本标准",
        confirmation_mode="session",
    ),
    write_spec(
        "payroll.position-cost.create",
        "payroll:position-cost:write",
        PositionCostCreate,
        PositionCostRow,
        f"POST {_PREFIX}position-costs/versions",
        domain="payroll",
        group="payroll",
        title_zh="新增岗位成本版本",
        confirmation_mode="session",
    ),
    write_spec(
        "payroll.position-cost.batch.apply",
        "payroll:position-cost:write",
        PositionCostBatchApplyCliInput,
        PositionCostBatchResult,
        f"POST {_PREFIX}position-costs/batch/apply",
        domain="payroll",
        group="payroll",
        title_zh="应用岗位成本批量变更",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="uuid5-command-actor-key-v1",
    ),
    write_spec(
        "payroll.position-cost.import",
        "payroll:position-cost:write",
        PositionCostImport,
        PositionCostImportOut,
        f"POST {_PREFIX}position-costs/import",
        domain="payroll",
        group="payroll",
        title_zh="预览或应用岗位成本CSV导入",
        confirmation_mode="session",
    ),
)

ALL_SPECS: tuple[OperationSpec, ...] = _READ_SPECS + _UPLOAD_SPECS + _WRITE_SPECS + _SENSITIVE_SPECS
SPECS_BY_ID = {spec.command_id: spec for spec in ALL_SPECS}


def cli_operations() -> tuple[OperationSpec, ...]:
    return ALL_SPECS


# ---------------------------------------------------------------------------
# Read / Upload / Ordinary Write Dispatch
# ---------------------------------------------------------------------------


def cli_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "payroll.cost-grade-rates.list":
        return services.cost_grade_rates(actor, params.get("month"))
    if command_id == "payroll.position-cost.list":
        return with_pagination(services.list_position_costs(actor, **params), params)
    if command_id == "payroll.position-cost.options":
        return with_pagination(services.position_cost_options(actor, **params), params)
    if command_id == "payroll.position-cost.summary":
        return with_pagination(services.current_position_cost_summary(actor, **params), params)
    if command_id == "payroll.position-cost.changes":
        return with_pagination(services.list_position_cost_changes(actor, **params), params)
    if command_id == "payroll.position-cost.import.archives":
        return with_pagination(services.list_position_cost_import_archives(actor, **params), params)
    if command_id == "payroll.position-cost.batch.preview":
        return services.preview_position_cost_batch(actor, params["commands"])
    raise ValueError(f"Unknown payroll read command: {command_id}")


def cli_upload_command(
    actor,
    command_id: str,
    params: dict,
    *,
    idempotency_key: str,
    operation_revision: str,
    upload,
    grant_id,
    request_id,
):
    from . import services

    if command_id == "payroll.position-cost.import.upload":
        return services.upload_position_cost_import_file(actor, upload)
    raise ValueError(f"Unknown payroll upload command: {command_id}")


def cli_upload_command_result(actor, command_id: str, idempotency_key: str):
    if command_id == "payroll.position-cost.import.upload":
        return {"status": "NOT_OBSERVED"}
    raise ValueError(f"Unknown payroll upload lookup: {command_id}")


def cli_write(actor, command_id: str, params: dict):
    from . import services

    if command_id == "payroll.position-cost.changes.retry":
        out = services.retry_position_cost_change_recalculation(actor, params["change_id"])
        return {"change_id": str(params["change_id"]), "snapshot": out}, out
    raise ValueError(f"Unknown payroll write command: {command_id}")


def cli_write_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id == "payroll.position-cost.changes.retry":
        services.list_position_cost_changes(actor, offset=0, limit=1)
        return reference["snapshot"]
    raise ValueError(f"Unknown payroll write result: {command_id}")


# ---------------------------------------------------------------------------
# Sensitive (Session-Confirmed) Preview / Execute / Result
# ---------------------------------------------------------------------------


def cli_sensitive_preview(actor, command_id: str, params: dict, *, lock: bool = False):
    from . import services
    from .use_cases.position_cost_access import authorize

    spec = SPECS_BY_ID[command_id]
    canonical = spec.input_schema.model_validate(params).model_dump(mode="json")

    if lock:
        lock_structure_mutation()

    if command_id == "payroll.cost-grade-rates.update":
        current = services.cost_grade_rates(actor, canonical["month"])
        if not current["can_edit"]:
            from django.core.exceptions import PermissionDenied

            raise PermissionDenied
        match = next(
            (item for item in current["items"] if item["label"] == canonical["label"]), None
        )
        if match is None:
            raise HttpError(404, "未找到指定分级成本标准")
        if match["version"] != canonical["expected_version"]:
            raise HttpError(409, "分级成本标准版本已变更，请刷新")
        return SensitivePreview(
            canonical,
            {
                "label": canonical["label"],
                "month": canonical["month"],
                "facts_digest": facts_digest(match),
            },
            {
                "action": command_id,
                "name": canonical["label"],
                "month": canonical["month"],
                "daily_rate": canonical["daily_rate"],
            },
        )

    if command_id == "payroll.position-cost.create":
        authorize(actor, "payroll.view_position_costs", "payroll.create_position_costs")
        return SensitivePreview(
            canonical,
            {"facts_digest": facts_digest(canonical)},
            {
                "action": command_id,
                "name": canonical["position_name"],
                "month": canonical["effective_month"],
                "daily_cost": canonical["daily_cost"],
            },
        )

    if command_id == "payroll.position-cost.batch.apply":
        preview = services.preview_position_cost_batch(actor, canonical["commands"])
        if preview["digest"] != canonical["preview_digest"]:
            raise HttpError(409, "岗位成本批处理预览已过期，请重新预览")
        return SensitivePreview(
            canonical,
            {
                "preview_digest": preview["digest"],
                "facts_digest": facts_digest(preview),
            },
            {
                "action": command_id,
                "item_count": len(canonical["commands"]),
                "group_count": len(preview["groups"]),
            },
        )

    if command_id == "payroll.position-cost.import":
        authorize(actor, "payroll.view_position_costs", "payroll.import_position_costs")
        return SensitivePreview(
            canonical,
            {
                "apply": canonical["apply"],
                "facts_digest": facts_digest(
                    {
                        "apply": canonical["apply"],
                        "preview_digest": canonical.get("preview_digest"),
                        "archive_id": canonical.get("archive_id"),
                        "content_len": len(canonical["content"]),
                    }
                ),
            },
            {
                "action": command_id,
                "apply": canonical["apply"],
                "archive_id": canonical.get("archive_id"),
            },
        )

    raise ValueError(f"Unknown payroll sensitive command: {command_id}")


def cli_sensitive_authorize_plan(
    actor, command_id: str, params: dict, bindings: dict, impact: dict
):
    from . import services
    from .use_cases.position_cost_access import authorize

    if command_id == "payroll.cost-grade-rates.update":
        return services.cost_grade_rates(actor, params["month"])
    if command_id == "payroll.position-cost.create":
        authorize(actor, "payroll.view_position_costs", "payroll.create_position_costs")
        return {"ok": True}
    if command_id == "payroll.position-cost.batch.apply":
        return services.preview_position_cost_batch(actor, params["commands"])
    if command_id == "payroll.position-cost.import":
        authorize(actor, "payroll.view_position_costs", "payroll.import_position_costs")
        return {"ok": True}
    raise ValueError(f"Unknown payroll authorize_plan: {command_id}")


def cli_sensitive_prepare(actor, command_id: str, params: dict):
    return None


@transaction.atomic
def cli_sensitive_execute(actor, command_id: str, params: dict, *, key: str, prepared):
    from . import services

    spec = SPECS_BY_ID[command_id]
    data = spec.input_schema.model_validate(params).model_dump()

    if command_id == "payroll.cost-grade-rates.update":
        label = data.pop("label")
        out = services.set_cost_grade_rate(actor, label, **data)
        return {"month": data["month"]}, out
    if command_id == "payroll.position-cost.create":
        out = services.create_position_cost(actor, **data)
        return {
            "row_id": out["id"],
            "position_name": data["position_name"],
            "effective_month": data["effective_month"],
        }, out
    if command_id == "payroll.position-cost.batch.apply":
        data["idempotency_key"] = _derived_uuid(command_id, actor.pk, key)
        out = services.apply_position_cost_batch(actor, **data)
        return {"snapshot": out}, out
    if command_id == "payroll.position-cost.import":
        out = services.import_position_costs(actor, **data)
        return {"snapshot": out}, out
    raise ValueError(f"Unknown payroll sensitive execute: {command_id}")


def cli_sensitive_result(actor, command_id: str, reference: dict):
    from . import services
    from .use_cases.position_cost_access import authorize

    if command_id == "payroll.cost-grade-rates.update":
        return services.cost_grade_rates(actor, reference["month"])
    if command_id == "payroll.position-cost.create":
        page = services.list_position_costs(
            actor,
            mode="history",
            position_name=reference["position_name"],
            month=reference["effective_month"],
            offset=0,
            limit=100,
        )
        for item in page["items"]:
            if item["id"] == reference["row_id"]:
                return item
        raise HttpError(404, "未找到岗位成本记录")
    if command_id == "payroll.position-cost.batch.apply":
        authorize(actor, "payroll.view_position_costs", "payroll.change_position_costs")
        return reference["snapshot"]
    if command_id == "payroll.position-cost.import":
        authorize(actor, "payroll.view_position_costs", "payroll.import_position_costs")
        return reference["snapshot"]
    raise ValueError(f"Unknown payroll sensitive result: {command_id}")
