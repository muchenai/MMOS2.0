"""CLI 参数严格复用 HTTP DTO；普通回执只存版本 ID，重放/查计划再次鉴权。"""

from ninja.errors import HttpError
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import UUID_IDEMPOTENCY_KEY_SCHEMA, derived_uuid, read_spec, write_spec
from erp_server.command_contracts import SensitivePreview

from . import commissions_services as commissions
from .schemas_commissions import (
    CommissionBatchOut,
    CommissionCostReceipt,
    CommissionCostUpload,
    CommissionExportOut,
    CommissionPurpose,
    CommissionTrialIn,
)
from .schemas_monthly_trial import MonthText

ROOT = "/api/v1/payroll/commissions/{month}"
DETAIL, TRIAL, CONFIRM, EXPORT = (
    "payroll.commissions." + tail for tail in ("detail", "trial", "confirm", "export")
)


COST = "payroll.commissions.cost-evidence"


class CommissionCostCommand(CommissionCostUpload):
    month: MonthText


class CommissionMonth(StrictSchema):
    month: MonthText


class CommissionDetailCommand(CommissionMonth):
    version: PositiveId | None = None


class CommissionConfirmCommand(CommissionMonth):
    purpose: CommissionPurpose = "PROJECT"
    expected_version: int = Field(gt=0)


class CommissionTrialCommand(CommissionTrialIn):
    month: MonthText


COMMON = {"domain": "payroll", "group": "payroll"}
SPECS = (
    write_spec(
        COST,
        "payroll:profit-commissions:manage",
        CommissionCostCommand,
        CommissionCostReceipt,
        "POST " + ROOT + "/cost-evidence",
        title_zh="暂存并核验单项目分项成本底表",
        idempotency_key_schema=UUID_IDEMPOTENCY_KEY_SCHEMA,
        **COMMON,
    ),
    read_spec(
        DETAIL,
        "payroll:profit-commissions:read",
        CommissionDetailCommand,
        CommissionBatchOut,
        "GET " + ROOT,
        title_zh="查询项目提成与历史试算",
        **COMMON,
    ),
    write_spec(
        TRIAL,
        "payroll:profit-commissions:manage",
        CommissionTrialCommand,
        CommissionBatchOut,
        "POST " + ROOT + "/trial",
        title_zh="拉取经营依据并试算项目提成",
        idempotency_key_schema=UUID_IDEMPOTENCY_KEY_SCHEMA,
        **COMMON,
    ),
    write_spec(
        CONFIRM,
        "payroll:profit-commissions:confirm",
        CommissionConfirmCommand,
        CommissionBatchOut,
        "POST " + ROOT + "/confirm",
        title_zh="确认项目过账或只发布绩效补充版",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="uuid5-command-actor-key-v1",
        **COMMON,
    ),
    read_spec(
        EXPORT,
        "payroll:profit-commissions:export",
        CommissionMonth,
        CommissionExportOut,
        "GET " + ROOT + "/export",
        title_zh="导出已确认标准项目提成",
        **COMMON,
    ),
)


def cli_read(actor, command_id, params):
    if command_id == DETAIL:
        return commissions.get_batch(actor, **params)
    if command_id == EXPORT:
        return commissions.export_results(actor, **params)
    raise ValueError("未知提成查询")


def cli_write(actor, command_id, params):
    if command_id == COST:
        out = commissions.stage_cost_evidence(actor, **params)
        return {"audit_id": out["audit_id"]}, out
    if command_id != TRIAL:
        raise ValueError("未知提成办理命令")
    out = commissions.trial(actor, **params)
    return {"revision_id": out["revision_id"]}, out


def cli_write_result(actor, command_id, reference):
    if command_id == COST:
        return commissions.cost_receipt(actor, reference["audit_id"])
    if command_id != TRIAL:
        raise ValueError("未知提成办理命令")
    return commissions.receipt(actor, reference["revision_id"], commissions.MANAGE)


def cli_sensitive_authorize_plan(actor, command_id, params, bindings, impact):
    if command_id != CONFIRM:
        raise ValueError("未知提成敏感命令")
    commissions.authorize(actor, commissions.CONFIRM)
    return {"ok": True}


def cli_sensitive_preview(actor, command_id, params, *, lock=False):
    cli_sensitive_authorize_plan(actor, command_id, params, {}, {})
    canonical = CommissionConfirmCommand.model_validate(params).model_dump(mode="json")
    out = commissions.get_batch(actor, canonical["month"])
    purpose = "PERFORMANCE_COMPLETION" if out["project_version"] else "PROJECT"
    if (
        not out["can_confirm"]
        or out["version"] != canonical["expected_version"]
        or canonical["purpose"] != purpose
    ):
        raise HttpError(409, "当前版本不可按所选用途确认，请先核对")
    return SensitivePreview(
        canonical,
        {"revision_id": out["revision_id"], "fingerprint": out["fingerprint"]},
        {
            "action": command_id,
            "month": out["month"],
            "version": out["version"],
            "purpose": purpose,
            "row_count": len(
                out["inputs"]["assessments"] if out["project_version"] else out["results"]
            ),
        },
    )


def cli_sensitive_execute(actor, command_id, params, *, key, prepared):
    if command_id != CONFIRM:
        raise ValueError("未知提成敏感命令")
    out = commissions.confirm(
        actor, **params, idempotency_key=derived_uuid(command_id, actor.pk, key)
    )
    return {"revision_id": out["revision_id"]}, out


def cli_sensitive_result(actor, command_id, reference):
    if command_id != CONFIRM:
        raise ValueError("未知提成敏感命令")
    return commissions.receipt(actor, reference["revision_id"], commissions.CONFIRM)
