"""备资 CLI 的回执只存领域主键。文件正文仅随首次受控导出返回。"""

from erp_server.cli_helpers import UUID_IDEMPOTENCY_KEY_SCHEMA, read_spec, write_spec

from .schemas_funding import (
    FundingDetail,
    FundingGenerateIn,
    FundingIdIn,
    FundingList,
    FundingMonthIn,
    FundingNoticeIdIn,
    FundingRetryOut,
    FundingStamp,
    FundingWorkbook,
)

ROOT = "/api/v1/payroll/funding"
PREFIX = "payroll.funding."
LIST, DETAIL, GENERATE, EXPORT, ATTACH, RETRY = (
    PREFIX + s
    for s in ("list", "detail", "generate", "export", "approval-attachment", "retry-notice")
)
READS = {LIST, DETAIL}
WRITES = {GENERATE, EXPORT, ATTACH, RETRY}


def _spec(factory, command, scope, schema, output, ref, title, **kwargs):
    return factory(
        command,
        scope,
        schema,
        output,
        ref.replace("@", ROOT),
        domain="payroll",
        group="payroll",
        title_zh=title,
        **kwargs,
    )


SPECS = (
    _spec(
        read_spec,
        LIST,
        "payroll:funding:read",
        FundingMonthIn,
        FundingList,
        "GET @/estimates",
        "查看月度备资预估版本",
    ),
    _spec(
        read_spec,
        DETAIL,
        "payroll:funding:read",
        FundingIdIn,
        FundingDetail,
        "GET @/estimates/{estimate_id}",
        "查看备资来源、完整度与正式偏差",
    ),
    _spec(
        write_spec,
        GENERATE,
        "payroll:funding:generate",
        FundingGenerateIn,
        FundingStamp,
        "POST @/estimates",
        "生成备资预估快照",
        idempotency_key_schema=UUID_IDEMPOTENCY_KEY_SCHEMA,
    ),
    _spec(
        write_spec,
        EXPORT,
        "payroll:funding:export",
        FundingIdIn,
        FundingWorkbook,
        "POST @/estimates/{estimate_id}/export",
        "导出财务备资预估 XLSX",
    ),
    _spec(
        write_spec,
        ATTACH,
        "payroll:salary-approval:export",
        FundingMonthIn,
        FundingWorkbook,
        "POST @/approval-attachment",
        "按当前固化试算导出飞书核对 XLSX",
    ),
    _spec(
        write_spec,
        RETRY,
        "payroll:funding:retry-notice",
        FundingNoticeIdIn,
        FundingRetryOut,
        "POST @/notices/{notice_id}/retry",
        "补发已失败的本人薪资提醒",
    ),
)


def cli_read(actor, command_id, params):
    from . import services

    if command_id == LIST:
        return services.funding.list_estimates(actor, **params)
    if command_id == DETAIL:
        return services.funding.detail(actor, **params)
    raise ValueError("未知备资查询")


def cli_write(actor, command_id, params):
    from . import services

    if command_id == GENERATE:
        out = services.funding.generate(actor, **params)
        return {"estimate_id": out["id"]}, out
    if command_id == EXPORT:
        out = services.funding.export_estimate(actor, **params)
    elif command_id == ATTACH:
        out = services.funding.approval_attachment(actor, **params)
    elif command_id == RETRY:
        out = services.funding.retry_own_notice(actor, **params)
    else:
        raise ValueError("未知备资操作")
    return {"audit_id": out["audit_id"]}, out


def cli_write_result(actor, command_id, reference):
    from . import services

    if command_id == GENERATE:
        return services.funding.receipt(actor, estimate_id=reference["estimate_id"])
    if command_id in {EXPORT, ATTACH}:
        return services.funding.export_receipt(
            actor, audit_id=reference["audit_id"], attachment=(command_id == ATTACH)
        )
    if command_id == RETRY:
        return services.funding.notice_receipt(actor, reference["audit_id"])
    raise ValueError("未知备资回执")
