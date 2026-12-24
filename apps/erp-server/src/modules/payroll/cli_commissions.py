"""CLI 参数严格复用 HTTP DTO；普通回执只存版本 ID，重放/查计划再次鉴权。"""

from ninja import Schema
from ninja.errors import HttpError
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    UUID_IDEMPOTENCY_KEY_SCHEMA,
    derived_uuid,
    download_spec,
    read_spec,
    upload_spec,
    write_spec,
)
from erp_server.command_contracts import SensitivePreview

from . import commissions_services as commissions
from .schemas_commissions import (
    CommissionAssessmentsParseOut,
    CommissionBatchOut,
    CommissionCostReceipt,
    CommissionCostUpload,
    CommissionExportOut,
    CommissionPersonOptionsOut,
    CommissionPurpose,
    CommissionTrialIn,
)
from .schemas_monthly_trial import MonthText

ROOT = "/api/v1/payroll/commissions/{month}"
DETAIL, TRIAL, CONFIRM, EXPORT = (
    "payroll.commissions." + tail for tail in ("detail", "trial", "confirm", "export")
)
PERSON_OPTIONS = "payroll.commissions.person-options"
COST_TEMPLATE = "payroll.commissions.cost-evidence.template"
COST_UPLOAD = "payroll.commissions.cost-evidence.upload"
ASSESSMENTS_TEMPLATE = "payroll.commissions.assessments.template"
ASSESSMENTS_PARSE = "payroll.commissions.assessments.parse"


COST = "payroll.commissions.cost-evidence"


class CommissionCostCommand(CommissionCostUpload):
    month: MonthText


class CommissionMonth(StrictSchema):
    month: MonthText


class CommissionPersonOptionsCommand(StrictSchema):
    keyword: str = Field(default="", max_length=100)


class CommissionFileCommand(CommissionMonth):
    file: str = Field(min_length=1, max_length=500)


class CommissionTemplateMeta(Schema):
    path: str
    size: int
    content_type: str | None = None


class CommissionDetailCommand(CommissionMonth):
    version: PositiveId | None = None


class CommissionConfirmCommand(CommissionMonth):
    purpose: CommissionPurpose = "PROJECT"
    expected_version: int = Field(gt=0)


class CommissionTrialCommand(CommissionTrialIn):
    month: MonthText


COMMON = {"domain": "payroll", "group": "payroll"}
SPECS = (
    read_spec(
        PERSON_OPTIONS,
        "payroll:profit-commissions:read",
        CommissionPersonOptionsCommand,
        CommissionPersonOptionsOut,
        "GET /api/v1/payroll/commissions/person-options",
        title_zh="按姓名或工号搜索提成绩效可选员工",
        **COMMON,
    ),
    download_spec(
        COST_TEMPLATE,
        "payroll:profit-commissions:template",
        CommissionMonth,
        CommissionTemplateMeta,
        "GET " + ROOT + "/cost-evidence/template",
        title_zh="下载待核定成本 Excel 模板",
        max_bytes=1024 * 1024,
        **COMMON,
    ),
    upload_spec(
        COST_UPLOAD,
        "payroll:profit-commissions:manage",
        CommissionFileCommand,
        CommissionCostReceipt,
        "POST " + ROOT + "/cost-evidence/upload",
        title_zh="上传待核定成本 Excel 文件并校验",
        file_field="file",
        max_bytes=1024 * 1024,
        **COMMON,
    ),
    download_spec(
        ASSESSMENTS_TEMPLATE,
        "payroll:profit-commissions:template",
        CommissionMonth,
        CommissionTemplateMeta,
        "GET " + ROOT + "/assessments/template",
        title_zh="下载职能绩效 Excel 模板",
        max_bytes=1024 * 1024,
        **COMMON,
    ),
    upload_spec(
        ASSESSMENTS_PARSE,
        "payroll:profit-commissions:manage",
        CommissionFileCommand,
        CommissionAssessmentsParseOut,
        "POST " + ROOT + "/assessments/parse",
        title_zh="解析上传的职能绩效模板文件",
        file_field="file",
        max_bytes=1024 * 1024,
        **COMMON,
    ),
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
    if command_id == PERSON_OPTIONS:
        return commissions.commission_person_options(actor, **params)
    if command_id == DETAIL:
        return commissions.get_batch(actor, **params)
    if command_id == EXPORT:
        return commissions.export_results(actor, **params)
    raise ValueError("未知提成查询")


def cli_download_command(actor, command_id, params):
    if command_id == COST_TEMPLATE:
        return commissions.build_cost_evidence_template(actor, params["month"])
    if command_id == ASSESSMENTS_TEMPLATE:
        return commissions.build_assessments_template(actor, params["month"])
    raise ValueError("未知提成模板下载命令")


def cli_upload_command_with_reference(
    actor, command_id, params, *, idempotency_key, operation_revision, upload, grant_id, request_id
):
    if command_id == COST_UPLOAD:
        out = commissions.upload_cost_evidence_excel(
            actor,
            params["month"],
            uploaded_file=upload,
            idempotency_key=derived_uuid(command_id, actor.pk, idempotency_key),
        )
        return {"audit_id": out["audit_id"]}, out
    if command_id == ASSESSMENTS_PARSE:
        out = commissions.parse_assessments_file(actor, params["month"], uploaded_file=upload)
        # 禁止将员工明文绩效行写入通用 CommandExecution.result_reference，仅留存脱敏计数元数据。
        return {"parsed": True, "month": params["month"], "row_count": len(out["rows"])}, out
    raise ValueError("未知提成上传命令")


def cli_upload_command(actor, command_id, params, **options):
    return cli_upload_command_with_reference(actor, command_id, params, **options)[1]


def cli_upload_command_result(actor, command_id, idempotency_key):
    commissions.authorize(actor, commissions.MANAGE)
    return {"status": "NOT_OBSERVED"}


def cli_upload_result_from_reference(actor, command_id, reference):
    if command_id == COST_UPLOAD:
        return commissions.cost_receipt(actor, reference["audit_id"])
    if command_id == ASSESSMENTS_PARSE:
        commissions.authorize(actor, commissions.MANAGE)
        raise HttpError(409, "绩效文件解析不持久化员工明文，请使用新幂等键重新上传文件")
    raise ValueError("未知提成上传回执命令")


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
