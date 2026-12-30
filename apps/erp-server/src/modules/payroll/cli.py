"""Phase 3 CLI adapter for Payroll cost-grade rates and position-cost management."""

from __future__ import annotations

from uuid import UUID

from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError
from pydantic import Field

from erp_server.business import NonEmpty, StrictSchema
from erp_server.cli_helpers import (
    derived_uuid,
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

from . import cli_monthly_draft as draft_cli
from .cli_attendance_fusion import (
    ATTENDANCE_FUSION_READ_IDS,
    ATTENDANCE_FUSION_READ_SPECS,
    ATTENDANCE_FUSION_UPLOAD_IDS,
    ATTENDANCE_FUSION_UPLOAD_SPECS,
    ATTENDANCE_FUSION_WRITE_IDS,
    ATTENDANCE_FUSION_WRITE_SPECS,
    attendance_fusion_cli_read,
    attendance_fusion_cli_upload,
    attendance_fusion_cli_upload_result,
    attendance_fusion_cli_write,
    attendance_fusion_cli_write_result,
)
from .cli_commission_ledgers import (
    COMMISSIONS_READ_IDS,
    COMMISSIONS_READ_SPECS,
    COMMISSIONS_UPLOAD_IDS,
    COMMISSIONS_UPLOAD_SPECS,
    COMMISSIONS_WRITE_IDS,
    COMMISSIONS_WRITE_SPECS,
    commissions_cli_read,
    commissions_cli_upload,
    commissions_cli_upload_result,
    commissions_cli_write,
    commissions_cli_write_result,
)
from .cli_cost_grade_center import (
    COST_GRADE_CENTER_READ_IDS,
    COST_GRADE_CENTER_READ_SPECS,
    COST_GRADE_CENTER_WRITE_IDS,
    COST_GRADE_CENTER_WRITE_SPECS,
    cost_grade_center_cli_read,
    cost_grade_center_cli_write,
    cost_grade_center_cli_write_result,
)
from .cli_foundation import (
    FOUNDATION_READ_IDS,
    FOUNDATION_READ_SPECS,
    FOUNDATION_WRITE_IDS,
    FOUNDATION_WRITE_SPECS,
    foundation_cli_read,
    foundation_cli_write,
    foundation_cli_write_result,
)
from .cli_social_security import (
    SOCIAL_SECURITY_READ_IDS,
    SOCIAL_SECURITY_READ_SPECS,
    SOCIAL_SECURITY_UPLOAD_IDS,
    SOCIAL_SECURITY_UPLOAD_SPECS,
    SOCIAL_SECURITY_WRITE_IDS,
    SOCIAL_SECURITY_WRITE_SPECS,
    social_security_cli_read,
    social_security_cli_upload,
    social_security_cli_upload_result,
    social_security_cli_write,
    social_security_cli_write_result,
)
from .cli_subsidies import (
    SUBSIDY_READ_IDS,
    SUBSIDY_READ_SPECS,
    SUBSIDY_UPLOAD_IDS,
    SUBSIDY_UPLOAD_SPECS,
    SUBSIDY_WRITE_IDS,
    SUBSIDY_WRITE_SPECS,
    subsidies_cli_read,
    subsidies_cli_upload,
    subsidies_cli_upload_result,
    subsidies_cli_write,
    subsidies_cli_write_result,
)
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
from .schemas_monthly_trial import MonthlySalaryTrialOut, MonthlySalaryTrialQuery

_PREFIX = "/api/v1/payroll/"


def _derived_uuid(command_id: str, actor_id: int, key: str) -> UUID:
    return derived_uuid(command_id, actor_id, key)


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
        "payroll.monthly-trial.list",
        "payroll:monthly-trial:read",
        MonthlySalaryTrialQuery,
        paged_output(MonthlySalaryTrialOut),
        f"GET {_PREFIX}monthly-trial",
        domain="payroll",
        group="payroll",
        title_zh="读取已封口月薪试算草稿",
    ),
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
        max_bytes=1_048_576,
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

ALL_SPECS: tuple[OperationSpec, ...] = (
    _READ_SPECS
    + _UPLOAD_SPECS
    + _WRITE_SPECS
    + _SENSITIVE_SPECS
    + FOUNDATION_READ_SPECS
    + FOUNDATION_WRITE_SPECS
    + ATTENDANCE_FUSION_READ_SPECS
    + ATTENDANCE_FUSION_WRITE_SPECS
    + ATTENDANCE_FUSION_UPLOAD_SPECS
    + draft_cli.DRAFT_SPECS
    + SUBSIDY_READ_SPECS
    + SUBSIDY_WRITE_SPECS
    + SUBSIDY_UPLOAD_SPECS
    + COMMISSIONS_READ_SPECS
    + COMMISSIONS_WRITE_SPECS
    + COMMISSIONS_UPLOAD_SPECS
    + SOCIAL_SECURITY_READ_SPECS
    + SOCIAL_SECURITY_WRITE_SPECS
    + SOCIAL_SECURITY_UPLOAD_SPECS
    + COST_GRADE_CENTER_READ_SPECS
    + COST_GRADE_CENTER_WRITE_SPECS
)
SPECS_BY_ID = {spec.command_id: spec for spec in ALL_SPECS}


def cli_operations() -> tuple[OperationSpec, ...]:
    return ALL_SPECS


# ---------------------------------------------------------------------------
# Read / Upload / Ordinary Write Dispatch
# ---------------------------------------------------------------------------


def cli_read(actor, command_id: str, params: dict):
    from . import services

    if command_id in draft_cli.READS:
        return draft_cli.draft_read(actor, command_id, params)
    if command_id == "payroll.monthly-trial.list":
        return with_pagination(services.monthly_salary_trial(actor, **params), params)
    if command_id in FOUNDATION_READ_IDS:
        return foundation_cli_read(actor, command_id, params)
    if command_id in ATTENDANCE_FUSION_READ_IDS:
        return attendance_fusion_cli_read(actor, command_id, params)
    if command_id in SUBSIDY_READ_IDS:
        return subsidies_cli_read(actor, command_id, params)
    if command_id in COMMISSIONS_READ_IDS:
        return commissions_cli_read(actor, command_id, params)
    if command_id in SOCIAL_SECURITY_READ_IDS:
        return social_security_cli_read(actor, command_id, params)
    if command_id in COST_GRADE_CENTER_READ_IDS:
        return cost_grade_center_cli_read(actor, command_id, params)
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


def cli_upload_command_with_reference(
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

    if command_id == draft_cli.STAGE:
        out = services.stage_statutory_batch(
            actor,
            salary_month=params["salary_month"],
            fee_month=params["fee_month"],
            entity_id=params["entity_id"],
            corrects_version=params.get("corrects_version"),
            fund_contribution_type=params.get("fund_contribution_type"),
            files=[upload],
            idempotency_key=str(_derived_uuid(command_id, actor.pk, idempotency_key)),
        )
        return {"batch_id": out["id"]}, out
    if command_id == "payroll.position-cost.import.upload":
        out = services.upload_position_cost_import_file(
            actor, upload, source_id=_derived_uuid(command_id, actor.pk, idempotency_key)
        )
        return {"archive_id": out["archive_id"]}, out
    if command_id in ATTENDANCE_FUSION_UPLOAD_IDS:
        return attendance_fusion_cli_upload(actor, command_id, params, upload=upload)
    if command_id in SUBSIDY_UPLOAD_IDS:
        return subsidies_cli_upload(actor, command_id, params, upload=upload)
    if command_id in COMMISSIONS_UPLOAD_IDS:
        return commissions_cli_upload(actor, command_id, params, upload=upload)
    if command_id in SOCIAL_SECURITY_UPLOAD_IDS:
        return social_security_cli_upload(actor, command_id, params, upload=upload)
    raise ValueError(f"Unknown payroll upload command: {command_id}")


def cli_upload_result_from_reference(actor, command_id: str, reference: dict):
    from . import services

    if command_id == draft_cli.STAGE:
        return draft_cli.draft_result(actor, command_id, reference)
    if command_id == "payroll.position-cost.import.upload":
        archive_id = reference.get("archive_id") or reference["snapshot"]["archive_id"]
        return services.position_cost_import_receipt(actor, archive_id, source=True)
    if command_id in ATTENDANCE_FUSION_UPLOAD_IDS:
        return attendance_fusion_cli_upload_result(actor, command_id, reference)
    if command_id in SUBSIDY_UPLOAD_IDS:
        return subsidies_cli_upload_result(actor, command_id, reference)
    if command_id in COMMISSIONS_UPLOAD_IDS:
        return commissions_cli_upload_result(actor, command_id, reference)
    if command_id in SOCIAL_SECURITY_UPLOAD_IDS:
        return social_security_cli_upload_result(actor, command_id, reference)
    raise ValueError(f"Unknown payroll upload lookup: {command_id}")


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
    _, out = cli_upload_command_with_reference(
        actor,
        command_id,
        params,
        idempotency_key=idempotency_key,
        operation_revision=operation_revision,
        upload=upload,
        grant_id=grant_id,
        request_id=request_id,
    )
    return out


def cli_upload_command_result(actor, command_id: str, idempotency_key: str):
    from .use_cases.position_cost_access import authorize
    from .use_cases.position_cost_projection import require_cost_input

    if command_id == draft_cli.STAGE:
        from .use_cases.payroll_access import PERM_MANAGE_STATUTORY, require_payroll_permission

        require_payroll_permission(actor, PERM_MANAGE_STATUTORY)
        return {"status": "NOT_OBSERVED"}
    if command_id == "payroll.position-cost.import.upload":
        authorize(actor, "payroll.view_position_costs", "payroll.import_position_costs")
        require_cost_input(actor)
        return {"status": "NOT_OBSERVED"}
    if command_id in ATTENDANCE_FUSION_UPLOAD_IDS:
        from .use_cases.payroll_access import (
            PERM_MANAGE_ATTENDANCE_FUSION,
            require_payroll_permission,
        )

        require_payroll_permission(actor, PERM_MANAGE_ATTENDANCE_FUSION)
        return {"status": "NOT_OBSERVED"}
    if command_id in SUBSIDY_UPLOAD_IDS:
        from .use_cases.payroll_access import (
            PERM_MANAGE_SUBSIDY_LEDGERS,
            require_payroll_permission,
        )

        require_payroll_permission(actor, PERM_MANAGE_SUBSIDY_LEDGERS)
        return {"status": "NOT_OBSERVED"}
    if command_id in COMMISSIONS_UPLOAD_IDS:
        from .use_cases.payroll_access import (
            PERM_MANAGE_COMMISSION_LEDGERS,
            require_payroll_permission,
        )

        require_payroll_permission(actor, PERM_MANAGE_COMMISSION_LEDGERS)
        return {"status": "NOT_OBSERVED"}
    if command_id in SOCIAL_SECURITY_UPLOAD_IDS:
        from .use_cases.payroll_access import (
            PERM_MANAGE_SOCIAL_SECURITY,
            require_payroll_permission,
        )

        require_payroll_permission(actor, PERM_MANAGE_SOCIAL_SECURITY)
        return {"status": "NOT_OBSERVED"}
    raise ValueError(f"Unknown payroll upload lookup: {command_id}")


def cli_write(actor, command_id: str, params: dict):
    from . import services

    if command_id in draft_cli.WRITES:
        return draft_cli.draft_write(actor, command_id, params)
    if command_id in FOUNDATION_WRITE_IDS:
        return foundation_cli_write(actor, command_id, params)
    if command_id in ATTENDANCE_FUSION_WRITE_IDS:
        return attendance_fusion_cli_write(actor, command_id, params)
    if command_id in SUBSIDY_WRITE_IDS:
        return subsidies_cli_write(actor, command_id, params)
    if command_id in COMMISSIONS_WRITE_IDS:
        return commissions_cli_write(actor, command_id, params)
    if command_id in SOCIAL_SECURITY_WRITE_IDS:
        return social_security_cli_write(actor, command_id, params)
    if command_id in COST_GRADE_CENTER_WRITE_IDS:
        return cost_grade_center_cli_write(actor, command_id, params)
    if command_id == "payroll.position-cost.changes.retry":
        out = services.retry_position_cost_change_recalculation(actor, params["change_id"])
        return {"change_id": str(params["change_id"]), "snapshot": out}, out
    raise ValueError(f"Unknown payroll write command: {command_id}")


def cli_write_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id in draft_cli.WRITES:
        return draft_cli.draft_result(actor, command_id, reference)
    if command_id in FOUNDATION_WRITE_IDS:
        return foundation_cli_write_result(actor, command_id, reference)
    if command_id in ATTENDANCE_FUSION_WRITE_IDS:
        return attendance_fusion_cli_write_result(actor, command_id, reference)
    if command_id in SUBSIDY_WRITE_IDS:
        return subsidies_cli_write_result(actor, command_id, reference)
    if command_id in COMMISSIONS_WRITE_IDS:
        return commissions_cli_write_result(actor, command_id, reference)
    if command_id in SOCIAL_SECURITY_WRITE_IDS:
        return social_security_cli_write_result(actor, command_id, reference)
    if command_id in COST_GRADE_CENTER_WRITE_IDS:
        return cost_grade_center_cli_write_result(actor, command_id, reference)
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
    from .use_cases.position_cost_projection import require_cost_input

    if command_id == draft_cli.CONFIRM:
        return draft_cli.confirm_preview(actor, params)
    spec = SPECS_BY_ID[command_id]
    validated = spec.input_schema.model_validate(params)
    canonical = validated.model_dump(mode="json", exclude_unset=True)
    typed = validated.model_dump()

    if lock:
        lock_structure_mutation()

    if command_id == "payroll.cost-grade-rates.update":
        current = services.cost_grade_rates(actor, canonical["month"])
        if not current["can_edit"]:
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
                "expected_version": canonical["expected_version"],
            },
        )

    if command_id == "payroll.position-cost.create":
        authorize(actor, "payroll.view_position_costs", "payroll.create_position_costs")
        require_cost_input(actor)
        existing = services.list_position_costs(
            actor,
            mode="history",
            position_name=canonical["position_name"],
            month=canonical["effective_month"],
            offset=0,
            limit=50,
        )
        existing_facts = [
            {"id": item["id"], "version": item.get("version")} for item in existing["items"]
        ]
        return SensitivePreview(
            canonical,
            {
                "position_name": canonical["position_name"],
                "effective_month": canonical["effective_month"],
                "facts_digest": facts_digest({"existing": existing_facts}),
            },
            {
                "action": command_id,
                "name": canonical["position_name"],
                "month": canonical["effective_month"],
                "existing_count": len(existing_facts),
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
        require_cost_input(actor)
        preview = services.import_position_costs(
            actor,
            content=typed["content"],
            apply=False,
            archive_id=typed.get("archive_id"),
        )
        if typed.get("apply") and typed.get("preview_digest") != preview["digest"]:
            raise HttpError(409, "岗位成本导入预览已过期，请重新预览")
        return SensitivePreview(
            canonical,
            {
                "apply": bool(typed.get("apply", False)),
                "preview_digest": preview["digest"],
                "archive_id": canonical.get("archive_id"),
                "facts_digest": facts_digest(
                    {
                        "digest": preview["digest"],
                        "total_count": preview["total_count"],
                        "created_count": preview["created_count"],
                        "archive_id": canonical.get("archive_id"),
                    }
                ),
            },
            {
                "action": command_id,
                "apply": bool(typed.get("apply", False)),
                "archive_id": canonical.get("archive_id"),
                "total_count": preview["total_count"],
            },
        )

    raise ValueError(f"Unknown payroll sensitive command: {command_id}")


def cli_sensitive_authorize_plan(
    actor, command_id: str, params: dict, bindings: dict, impact: dict
):
    from . import services
    from .use_cases.position_cost_access import authorize
    from .use_cases.position_cost_projection import require_cost_input

    if command_id == draft_cli.CONFIRM:
        from .use_cases.payroll_access import PERM_CONFIRM_STATUTORY, require_payroll_permission

        require_payroll_permission(actor, PERM_CONFIRM_STATUTORY)
        if params.get("corrects_version") is not None:
            require_payroll_permission(actor, "payroll.correct_statutory_tax")
        return {"ok": True}
    if command_id == "payroll.cost-grade-rates.update":
        current = services.cost_grade_rates(actor, params["month"])
        if not current["can_edit"]:
            raise PermissionDenied
        return current
    if command_id == "payroll.position-cost.create":
        authorize(actor, "payroll.view_position_costs", "payroll.create_position_costs")
        require_cost_input(actor)
        return {"ok": True}
    if command_id == "payroll.position-cost.batch.apply":
        return services.preview_position_cost_batch(actor, params["commands"])
    if command_id == "payroll.position-cost.import":
        authorize(actor, "payroll.view_position_costs", "payroll.import_position_costs")
        require_cost_input(actor)
        return {"ok": True}
    raise ValueError(f"Unknown payroll authorize_plan: {command_id}")


def cli_sensitive_prepare(actor, command_id: str, params: dict):
    if command_id == "payroll.position-cost.import" and params.get("apply"):
        from . import services

        return services.prepare_position_cost_import(
            actor,
            content=params["content"],
            preview_digest=params["preview_digest"],
            archive_id=params.get("archive_id"),
        )
    return None


def cli_sensitive_execute(actor, command_id: str, params: dict, *, key: str, prepared):
    from . import services

    spec = SPECS_BY_ID[command_id]
    data = spec.input_schema.model_validate(params).model_dump()

    if command_id == draft_cli.CONFIRM:
        out = services.confirm_statutory_batch(
            actor, **data, idempotency_key=str(_derived_uuid(command_id, actor.pk, key))
        )
        return {"batch_id": out["id"]}, out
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
        operations = sorted({cmd["operation"] for cmd in data["commands"]})
        data["idempotency_key"] = _derived_uuid(command_id, actor.pk, key)
        out = services.apply_position_cost_batch(actor, **data)
        return {"operations": operations, "snapshot": out}, out
    if command_id == "payroll.position-cost.import":
        if data["apply"]:
            if prepared is None:
                raise HttpError(409, "缺少已确认导入的归档")
            out = services.import_position_costs(actor, **data, prepared_archive_id=prepared)
            return {"archive_id": out["archive_id"]}, out
        out = services.import_position_costs(actor, **data)
        return {"snapshot": out}, out
    raise ValueError(f"Unknown payroll sensitive execute: {command_id}")


def cli_sensitive_result(actor, command_id: str, reference: dict):
    from . import services
    from .use_cases.position_cost_access import authorize
    from .use_cases.position_cost_projection import require_cost_input

    if command_id == draft_cli.CONFIRM:
        return draft_cli.draft_result(actor, command_id, reference)
    if command_id == "payroll.cost-grade-rates.update":
        current = services.cost_grade_rates(actor, reference["month"])
        if not current["can_edit"]:
            raise PermissionDenied
        return current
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
        op_perm = {
            "CREATE": "payroll.create_position_costs",
            "UPDATE": "payroll.change_position_costs",
            "DELETE": "payroll.delete_position_costs",
        }
        ops = reference.get("operations") or ["UPDATE"]
        codes = ["payroll.view_position_costs", *(op_perm[op] for op in ops if op in op_perm)]
        authorize(actor, *dict.fromkeys(codes))
        return reference["snapshot"]
    if command_id == "payroll.position-cost.import":
        if "archive_id" in reference:
            return services.position_cost_import_receipt(
                actor, reference["archive_id"], source=False
            )
        snapshot = reference["snapshot"]
        if snapshot.get("archive_id") and snapshot.get("preview") is False:
            return services.position_cost_import_receipt(
                actor, snapshot["archive_id"], source=False
            )
        authorize(actor, "payroll.view_position_costs", "payroll.import_position_costs")
        require_cost_input(actor)
        return snapshot
    raise ValueError(f"Unknown payroll sensitive result: {command_id}")
