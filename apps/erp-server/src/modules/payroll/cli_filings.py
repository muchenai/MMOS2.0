"""报税命令与网页共用权限、申报确认版本和受控二进制下载。"""

from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    UUID_IDEMPOTENCY_KEY_SCHEMA,
    download_spec,
    facts_digest,
    read_spec,
    write_spec,
)
from erp_server.command_contracts import SensitivePreview

from .schemas_filing import FilingDecision, FilingJob, FilingLedger, FilingReceipt, FilingRequest
from .schemas_payslips import SlipDownloadMeta, SlipMonthIn
from .use_cases.filing_access import COMPENSATION, PREPARE, permitted_entities

ROOT = "/api/v1/payroll/tax-filings"
PREFIX = "payroll.tax-filings."
SCOPE = "payroll:tax-filings:"
DOMAIN = {"domain": "payroll", "group": "payroll"}


class FilingJobIn(StrictSchema):
    job_id: PositiveId


SPECS = (
    read_spec(
        PREFIX + "list",
        SCOPE + "read",
        SlipMonthIn,
        FilingLedger,
        "GET " + ROOT,
        title_zh="核对收入分项及申报文件",
        **DOMAIN,
    ),
    write_spec(
        PREFIX + "confirm",
        SCOPE + "confirm",
        FilingDecision,
        FilingReceipt,
        "POST " + ROOT + "/confirm",
        title_zh="确认申报收入及补偿单报金额",
        confirmation_mode="session",
        idempotency_key_schema=UUID_IDEMPOTENCY_KEY_SCHEMA,
        **DOMAIN,
    ),
    write_spec(
        PREFIX + "export",
        SCOPE + "prepare",
        FilingRequest,
        FilingJob,
        "POST " + ROOT + "/exports",
        title_zh="按主体生成申报底表",
        idempotency_key_schema=UUID_IDEMPOTENCY_KEY_SCHEMA,
        **DOMAIN,
    ),
    read_spec(
        PREFIX + "status",
        SCOPE + "read",
        FilingJobIn,
        FilingJob,
        "GET " + ROOT + "/exports/{job_id}",
        title_zh="查询申报底表生成状态",
        **DOMAIN,
    ),
    download_spec(
        PREFIX + "download",
        SCOPE + "download",
        FilingJobIn,
        SlipDownloadMeta,
        "GET " + ROOT + "/exports/{job_id}/download",
        title_zh="审计下载申报底表",
        **DOMAIN,
    ),
)


def _service():
    from . import services

    return services.tax_filings


def cli_read(actor, command_id, params):
    return {PREFIX + "list": _service().ledger, PREFIX + "status": _service().status}[command_id](
        actor, **params
    )


def cli_write(actor, command_id, params):
    if command_id != PREFIX + "export":
        raise PermissionDenied
    result = _service().request_export(actor, **FilingRequest.model_validate(params).model_dump())
    return {"job_id": result["id"]}, result


def cli_write_result(actor, command_id, reference):
    return _service().status(actor, reference["job_id"])


def cli_sensitive_authorize_plan(actor, command_id, params, bindings, impact):
    entities = {p["entity_id"] for p in params["parts"]}
    if not entities <= permitted_entities(actor, PREPARE) or (
        params["compensation"] is not None
        and not entities <= permitted_entities(actor, COMPENSATION)
    ):
        raise PermissionDenied
    return {"ok": True}


def cli_sensitive_preview(actor, command_id, params, *, lock=False):
    data = FilingDecision.model_validate(params).model_dump(mode="json")
    cli_sensitive_authorize_plan(actor, command_id, data, None, None)
    rows = _service().ledger(actor, data["month"])["items"]
    item = next((row for row in rows if row["person_id"] == data["person_id"]), None)
    if not item or not item["can_edit"]:
        raise PermissionDenied
    if (
        item["version"] != data["expected_version"]
        or item["source_digest"] != data["source_digest"]
    ):
        raise HttpError(409, "工资依据或申报版本已变更")
    return SensitivePreview(
        data,
        {"facts_digest": facts_digest(item)},
        {"month": data["month"], "person_id": item["person_id"], "parts": len(data["parts"])},
    )


def cli_sensitive_execute(actor, command_id, params, *, key, prepared):
    if str(params["idempotency_key"]) != str(key):
        raise HttpError(409, "领域幂等键不符")
    result = _service().confirm(actor, **FilingDecision.model_validate(params).model_dump())
    return {"filing_key": str(key)}, result


def cli_sensitive_result(actor, command_id, reference):
    return _service().receipt(actor, reference["filing_key"])


def cli_download_command(actor, command_id, params):
    return _service().download(actor, **params)
