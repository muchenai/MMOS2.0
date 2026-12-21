"""工资条 CLI 与 HTTP 同走领域服务；普通 CLI 只持回执 ID，二进制不进入 JSON。"""

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    UUID_IDEMPOTENCY_KEY_SCHEMA,
    download_spec,
    paged_output,
    read_spec,
    with_pagination,
    write_spec,
)

from .schemas_payslips import (
    BankOptionsOut,
    EmployeeSlipOut,
    InternalSlipOut,
    SalarySettlementIn,
    SlipCountOut,
    SlipDownloadMeta,
    SlipExportIn,
    SlipExportListOut,
    SlipExportOut,
    SlipExportReceiptOut,
    SlipKeyIn,
    SlipLedgerOut,
    SlipMonthIn,
    SlipPeriodOut,
    SlipQuery,
    SlipRegisterIn,
    SlipRetryGenerationIn,
    SlipSummaryOut,
)

ROOT = "/api/v1/payroll/payslips/"
PREFIX = "payroll.payslips."
FIN = "payroll.settlement."


class SlipEntryIn(StrictSchema):
    entry_id: PositiveId


class SlipRegistrationCmd(SlipRegisterIn):
    entry_id: PositiveId


class PayslipJobIn(StrictSchema):
    job_id: PositiveId


class PayslipRetryCmd(SlipKeyIn):
    job_id: PositiveId


def _spec(factory, name, scope, inputs, output, path, title):
    method, suffix = path.split(" ")
    kwargs = (
        {"idempotency_key_schema": UUID_IDEMPOTENCY_KEY_SCHEMA} if factory == write_spec else {}
    )
    return factory(
        name,
        "payroll:"
        + (scope + "-read" if scope.endswith(":export") and factory != write_spec else scope),
        inputs,
        output,
        method + " " + ROOT + suffix,
        domain="payroll",
        group="payroll",
        title_zh=title,
        **kwargs,
    )


_specs = [
    _spec(
        read_spec,
        FIN + "bank-options",
        "settlement:export",
        SlipMonthIn,
        BankOptionsOut,
        "GET bank-options",
        "查询发薪主体及归档版本",
    ),
    _spec(
        read_spec,
        PREFIX + "period",
        "payslips:read",
        SlipMonthIn,
        SlipPeriodOut,
        "GET period",
        "查询工资月锁账资格",
    ),
    _spec(
        read_spec,
        PREFIX + "list",
        "payslips:read",
        SlipQuery,
        paged_output(SlipLedgerOut),
        "GET entries",
        "筛选工资条台账",
    ),
    _spec(
        read_spec,
        PREFIX + "summary",
        "payslips:summary",
        SlipMonthIn,
        SlipSummaryOut,
        "GET summary",
        "查询整月汇总（不含个人）",
    ),
    _spec(
        read_spec,
        PREFIX + "preview",
        "payslips:read",
        SlipEntryIn,
        EmployeeSlipOut,
        "GET entries/{entry_id}/preview",
        "预览当前员工版工资条",
    ),
    _spec(
        read_spec,
        PREFIX + "reconcile",
        "payslips:reconcile-read",
        SlipEntryIn,
        InternalSlipOut,
        "GET entries/{entry_id}/reconcile",
        "独立权限核对工资条与历史",
    ),
    _spec(
        write_spec,
        PREFIX + "retry-generation",
        "payslips:manage",
        SlipRetryGenerationIn,
        SlipCountOut,
        "POST retry-generation",
        "重试归档工资条生成失败人员",
    ),
    _spec(
        write_spec,
        PREFIX + "register",
        "payslips:manage",
        SlipRegistrationCmd,
        SlipCountOut,
        "POST entries/{entry_id}/register",
        "登记送达或线下异议处理",
    ),
]
for prefix, scope, path, schema, label in [
    (PREFIX, "payslips:export", "exports", SlipExportIn, "工资条"),
    (FIN, "settlement:export", "settlements", SalarySettlementIn, "发薪表"),
]:
    _specs.extend(
        [
            _spec(
                write_spec,
                prefix + "export",
                scope,
                schema,
                SlipExportReceiptOut,
                "POST " + path,
                "申请受控导出" + label,
            ),
            _spec(
                read_spec,
                prefix + "jobs",
                scope,
                SlipMonthIn,
                SlipExportListOut,
                "GET " + path,
                "查询本月本人" + label + "导出",
            ),
            _spec(
                read_spec,
                prefix + "status",
                scope,
                PayslipJobIn,
                SlipExportOut,
                "GET " + path + "/{job_id}",
                "查看" + label + "导出状态",
            ),
            _spec(
                write_spec,
                prefix + "retry",
                scope,
                PayslipRetryCmd,
                SlipExportReceiptOut,
                "POST " + path + "/{job_id}/retry",
                "重试" + label + "导出任务",
            ),
            _spec(
                download_spec,
                prefix + "download",
                scope,
                PayslipJobIn,
                SlipDownloadMeta,
                "GET " + path + "/{job_id}/download",
                "审计下载" + label + "文件",
            ),
        ]
    )
SPECS = tuple(_specs)
READS = {s.command_id for s in SPECS if s.risk == "read" and s.transport != "download"}
WRITES = {s.command_id for s in SPECS if s.risk == "write"}
DOWNLOADS = {s.command_id for s in SPECS if s.transport == "download"}


def _service():
    from . import services

    return services.payslips


def cli_read(actor, command_id, params):
    service = _service()
    if command_id not in READS:
        raise ValueError("未知工资条查询")
    op = command_id.rsplit(".", 1)[-1]
    if op == "list":
        return with_pagination(service.ledger(actor, **params), params)
    if op == "jobs":
        return service.listed(actor, formal=command_id.startswith(FIN), **params)
    if op == "status":
        return service.status(actor, formal=command_id.startswith(FIN), **params)
    return {
        "period": service.period,
        "bank-options": service.bank_options,
        "preview": service.preview,
        "reconcile": service.reconcile,
        "summary": service.summary,
    }[op](actor, **params)


def cli_write(actor, command_id, params):
    service = _service()
    if command_id not in WRITES:
        raise ValueError("未知工资条操作")
    op = command_id.rsplit(".", 1)[-1]
    if op in {"export", "retry"}:
        fn = service.request_export if op == "export" else service.retry_export
        out = fn(actor, formal=command_id.startswith(FIN), **params)
    else:
        out = (service.retry_generation if op == "retry-generation" else service.register)(
            actor, **params
        )
    return {"receipt_id": out["receipt_id"]}, out


def cli_write_result(actor, command_id, reference):
    if command_id not in WRITES:
        raise ValueError("未知工资条回执")
    return _service().read_receipt(
        actor,
        reference["receipt_id"],
        action=command_id.rsplit(".", 1)[-1],
        formal=command_id.startswith(FIN),
    )


def cli_download_command(actor, command_id, params):
    if command_id not in DOWNLOADS:
        raise ValueError("未知工资条下载")
    return _service().download(actor, formal=command_id.startswith(FIN), **params)
