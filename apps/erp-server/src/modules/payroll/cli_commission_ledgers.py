"""MMOS 2.16.0 薪资体系一期闭环五（财务提成导入、PM 历史亏损与 Offer 保底就高）CLI 适配层。

覆盖全部 15 个 `/api/v1/payroll/commissions/*` 接口：
- 只读 scope `payroll:commissions:read` 纳入 RESTRICTED_READ_SCOPES，严禁泄露到 all:read；
- 所有写/上传/导出命令的 `result_reference` 仅保存非敏主键或审计 ID，
  绝不持久化明文金额、姓名快照或 CSV 正文。
"""

from __future__ import annotations

from ninja.errors import HttpError
from pydantic import Field

from erp_server.business import NonEmpty, PositiveId, StrictSchema
from erp_server.cli_helpers import read_spec, upload_spec, write_spec
from erp_server.command_contracts import OperationSpec

from .schemas_commission_ledgers import (
    CommissionBatchesListOut,
    CommissionCalculateIn,
    CommissionCalculateOut,
    CommissionCsvExportOut,
    CommissionExportIn,
    CommissionImportConfirmOut,
    CommissionImportPreviewOut,
    CommissionImportRowOut,
    CommissionMonthQuery,
    CommissionOverviewOut,
    CommissionResultsListOut,
    CommissionResultsQuery,
    PmLossEntryOut,
    PmLossEntrySaveIn,
    PmLossListOut,
    PmLossListQuery,
    PmLossOpeningImportOut,
    PmLossPersonOptionsOut,
    PmLossPersonOptionsQuery,
    PositiveManagerPoolOut,
)

_PREFIX = "/api/v1/payroll/"
_MAX_UPLOAD_BYTES = 10 * 1024 * 1024


class CommissionPreviewUploadInput(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    file: NonEmpty = Field(max_length=500)


class CommissionConfirmUploadInput(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    file: NonEmpty = Field(max_length=500)
    note: str = Field(default="", max_length=500)


class PmLossOpeningUploadInput(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    file: NonEmpty = Field(max_length=500)
    note: str = Field(default="", max_length=500)


class CommissionRowRemarksCommandInput(StrictSchema):
    row_id: PositiveId
    remarks: str = Field(default="", max_length=500)


class CommissionLossAckCommandInput(StrictSchema):
    row_id: PositiveId
    note: str = Field(default="", max_length=500)


COMMISSIONS_READ_SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "payroll.commissions.overview",
        "payroll:commissions:read",
        CommissionMonthQuery,
        CommissionOverviewOut,
        f"GET {_PREFIX}commissions/overview",
        domain="payroll",
        group="payroll",
        title_zh="财务提成与PM保底台账月度总览",
    ),
    read_spec(
        "payroll.commissions.batches.list",
        "payroll:commissions:read",
        CommissionMonthQuery,
        CommissionBatchesListOut,
        f"GET {_PREFIX}commissions/batches",
        domain="payroll",
        group="payroll",
        title_zh="财务提成导入批次历史查询",
    ),
    read_spec(
        "payroll.commissions.results.list",
        "payroll:commissions:read",
        CommissionResultsQuery,
        CommissionResultsListOut,
        f"GET {_PREFIX}commissions/results",
        domain="payroll",
        group="payroll",
        title_zh="财务提成明细与PM保底就高结果查询",
    ),
    read_spec(
        "payroll.commissions.pm-losses.list",
        "payroll:commissions:read",
        PmLossListQuery,
        PmLossListOut,
        f"GET {_PREFIX}commissions/pm-losses",
        domain="payroll",
        group="payroll",
        title_zh="PM历史亏损月度结转与抵扣台账查询",
    ),
    read_spec(
        "payroll.commissions.pm-losses.person-options",
        "payroll:commissions:read",
        PmLossPersonOptionsQuery,
        PmLossPersonOptionsOut,
        f"GET {_PREFIX}commissions/pm-losses/person-options",
        domain="payroll",
        group="payroll",
        title_zh="PM历史亏损台账可选人员与上期余额查询",
    ),
    read_spec(
        "payroll.commissions.positive-manager-pool.list",
        "payroll:commissions:read",
        CommissionMonthQuery,
        PositiveManagerPoolOut,
        f"GET {_PREFIX}commissions/positive-manager-pool",
        domain="payroll",
        group="payroll",
        title_zh="有正提成经理合计样本池查询",
    ),
)

COMMISSIONS_UPLOAD_SPECS: tuple[OperationSpec, ...] = (
    upload_spec(
        "payroll.commissions.import.preview",
        "payroll:commissions:write",
        CommissionPreviewUploadInput,
        CommissionImportPreviewOut,
        f"POST {_PREFIX}commissions/import/preview",
        domain="payroll",
        group="payroll",
        title_zh="上传并校验预览财务提成汇总表",
        file_field="file",
        max_bytes=_MAX_UPLOAD_BYTES,
    ),
    upload_spec(
        "payroll.commissions.import.confirm",
        "payroll:commissions:write",
        CommissionConfirmUploadInput,
        CommissionImportConfirmOut,
        f"POST {_PREFIX}commissions/import/confirm",
        domain="payroll",
        group="payroll",
        title_zh="确认导入财务提成汇总表入库",
        file_field="file",
        max_bytes=_MAX_UPLOAD_BYTES,
    ),
    upload_spec(
        "payroll.commissions.pm-losses.opening-import",
        "payroll:commissions:write",
        PmLossOpeningUploadInput,
        PmLossOpeningImportOut,
        f"POST {_PREFIX}commissions/pm-losses/opening-import",
        domain="payroll",
        group="payroll",
        title_zh="批量导入PM历史未抵扣亏损期初余额",
        file_field="file",
        max_bytes=_MAX_UPLOAD_BYTES,
    ),
)

COMMISSIONS_WRITE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "payroll.commissions.import-rows.remarks",
        "payroll:commissions:write",
        CommissionRowRemarksCommandInput,
        CommissionImportRowOut,
        f"POST {_PREFIX}commissions/import-rows/{{row_id}}/remarks",
        domain="payroll",
        group="payroll",
        title_zh="更新财务提成导入明细备注",
    ),
    write_spec(
        "payroll.commissions.import-rows.acknowledge-loss",
        "payroll:commissions:write",
        CommissionLossAckCommandInput,
        CommissionImportRowOut,
        f"POST {_PREFIX}commissions/import-rows/{{row_id}}/acknowledge-loss",
        domain="payroll",
        group="payroll",
        title_zh="确认PM历史亏损核对提醒已复核",
    ),
    write_spec(
        "payroll.commissions.pm-losses.save",
        "payroll:commissions:write",
        PmLossEntrySaveIn,
        PmLossEntryOut,
        f"POST {_PREFIX}commissions/pm-losses/save",
        domain="payroll",
        group="payroll",
        title_zh="登记或编辑PM月度亏损与盈利抵扣台账",
    ),
    write_spec(
        "payroll.commissions.calculate",
        "payroll:commissions:write",
        CommissionCalculateIn,
        CommissionCalculateOut,
        f"POST {_PREFIX}commissions/calculate",
        domain="payroll",
        group="payroll",
        title_zh="执行当月PM Offer保底按工作日历折算与就高核算",
    ),
    write_spec(
        "payroll.commissions.export.final",
        "payroll:commissions:export",
        CommissionExportIn,
        CommissionCsvExportOut,
        f"POST {_PREFIX}commissions/export/final",
        domain="payroll",
        group="payroll",
        title_zh="受控导出PM保底就高后最终项目提成表CSV",
    ),
    write_spec(
        "payroll.commissions.export.positive-manager-pool",
        "payroll:commissions:export",
        CommissionExportIn,
        CommissionCsvExportOut,
        f"POST {_PREFIX}commissions/export/positive-manager-pool",
        domain="payroll",
        group="payroll",
        title_zh="受控导出有正提成经理合计样本池CSV",
    ),
)

COMMISSIONS_READ_IDS = frozenset(spec.command_id for spec in COMMISSIONS_READ_SPECS)
COMMISSIONS_UPLOAD_IDS = frozenset(spec.command_id for spec in COMMISSIONS_UPLOAD_SPECS)
COMMISSIONS_WRITE_IDS = frozenset(spec.command_id for spec in COMMISSIONS_WRITE_SPECS)


def commissions_cli_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "payroll.commissions.overview":
        return services.commissions_overview(actor, **params)
    if command_id == "payroll.commissions.batches.list":
        return services.list_commission_batches(actor, **params)
    if command_id == "payroll.commissions.results.list":
        return services.list_commission_results(actor, **params)
    if command_id == "payroll.commissions.pm-losses.list":
        return services.list_pm_loss_entries(actor, **params)
    if command_id == "payroll.commissions.pm-losses.person-options":
        return services.list_pm_loss_person_options(actor, **params)
    if command_id == "payroll.commissions.positive-manager-pool.list":
        return services.list_positive_manager_pool(actor, **params)
    raise ValueError(f"Unknown payroll commissions read command: {command_id}")


def commissions_cli_write(actor, command_id: str, params: dict):
    from . import services

    if command_id == "payroll.commissions.import-rows.remarks":
        out = services.update_commission_row_remarks(actor, **params)
        return {"row_id": out["id"]}, out
    if command_id == "payroll.commissions.import-rows.acknowledge-loss":
        out = services.acknowledge_commission_loss_alert(actor, **params)
        return {"row_id": out["id"]}, out
    if command_id == "payroll.commissions.pm-losses.save":
        out = services.save_pm_loss_entry(actor, **params)
        return {"entry_id": out["id"]}, out
    if command_id == "payroll.commissions.calculate":
        out = services.calculate_commissions_for_month(actor, **params)
        return {"audit_log_id": out["audit_log_id"]}, out
    if command_id == "payroll.commissions.export.final":
        out = services.export_final_commissions_csv(actor, **params)
        return {"audit_log_id": out["audit_log_id"]}, out
    if command_id == "payroll.commissions.export.positive-manager-pool":
        out = services.export_positive_manager_pool_csv(actor, **params)
        return {"audit_log_id": out["audit_log_id"]}, out
    raise ValueError(f"Unknown payroll commissions write command: {command_id}")


def commissions_cli_write_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id in {
        "payroll.commissions.import-rows.remarks",
        "payroll.commissions.import-rows.acknowledge-loss",
    }:
        return services.get_commission_import_row(actor, reference["row_id"])
    if command_id == "payroll.commissions.pm-losses.save":
        return services.get_pm_loss_entry(actor, reference["entry_id"])
    if command_id == "payroll.commissions.calculate":
        return services.get_commission_calculate_replay(actor, reference["audit_log_id"])
    if command_id in {
        "payroll.commissions.export.final",
        "payroll.commissions.export.positive-manager-pool",
    }:
        return services.get_commission_export_replay(actor, reference["audit_log_id"])
    raise ValueError(f"Unknown payroll commissions write result: {command_id}")


def commissions_cli_upload(actor, command_id: str, params: dict, *, upload):
    from . import services

    raw_bytes = upload.read(_MAX_UPLOAD_BYTES + 1)
    if len(raw_bytes) > _MAX_UPLOAD_BYTES:
        raise HttpError(422, "上传文件大小不能超过 10MB")
    filename = getattr(upload, "name", None) or params.get("file") or "upload.xlsx"

    if command_id == "payroll.commissions.import.preview":
        out = services.preview_commission_import(
            actor, month=params["month"], filename=filename, raw_bytes=raw_bytes
        )
        # 绝不向 assistant reference 落盘金额或人员明细，仅保留非敏摘要元数据
        ref = {
            "month": out["month"],
            "sheet_name": out["sheet_name"],
            "source_filename": out["source_filename"],
            "source_sha256": out["source_sha256"],
            "total_rows": out["total_rows"],
            "valid_rows": out["valid_rows"],
            "error_count": out["error_count"],
            "loss_alert_count": out["loss_alert_count"],
            "can_confirm": out["can_confirm"],
        }
        return ref, out
    if command_id == "payroll.commissions.import.confirm":
        out = services.confirm_commission_import(
            actor,
            month=params["month"],
            filename=filename,
            raw_bytes=raw_bytes,
            note=params.get("note", ""),
        )
        return {
            "batch_id": out["batch"]["id"],
            "superseded_batch_id": out["superseded_batch_id"],
            "audit_log_id": out["audit_log_id"],
        }, out
    if command_id == "payroll.commissions.pm-losses.opening-import":
        out = services.import_pm_loss_opening(
            actor,
            month=params["month"],
            filename=filename,
            raw_bytes=raw_bytes,
            note=params.get("note", ""),
        )
        return {
            "batch_id": out["batch_id"],
            "audit_log_id": out["audit_log_id"],
            "meta": {
                "month": out["month"],
                "source_filename": out["source_filename"],
                "source_sha256": out["source_sha256"],
                "total_rows": out["total_rows"],
                "error_count": out["error_count"],
            },
        }, out
    raise ValueError(f"Unknown payroll commissions upload command: {command_id}")


def commissions_cli_upload_result(actor, command_id: str, reference: dict):
    from . import services
    from .use_cases.payroll_access import (
        PERM_MANAGE_COMMISSION_LEDGERS,
        require_payroll_permission,
    )

    if command_id == "payroll.commissions.import.preview":
        require_payroll_permission(actor, PERM_MANAGE_COMMISSION_LEDGERS)
        return {
            "month": str(reference.get("month") or ""),
            "sheet_name": str(reference.get("sheet_name") or ""),
            "source_filename": str(reference.get("source_filename") or ""),
            "source_sha256": str(reference.get("source_sha256") or ""),
            "total_rows": int(reference.get("total_rows") or 0),
            "valid_rows": int(reference.get("valid_rows") or 0),
            "error_count": int(reference.get("error_count") or 0),
            "total_commission": "0.00",
            "loss_alert_count": int(reference.get("loss_alert_count") or 0),
            "can_confirm": bool(reference.get("can_confirm")),
            "errors": [],
            "preview_rows": [],
        }
    if command_id == "payroll.commissions.import.confirm":
        return services.get_commission_confirm_replay(
            actor,
            batch_id=reference["batch_id"],
            superseded_batch_id=reference.get("superseded_batch_id"),
            audit_log_id=reference["audit_log_id"],
        )
    if command_id == "payroll.commissions.pm-losses.opening-import":
        return services.get_pm_loss_opening_replay(
            actor,
            batch_id=reference.get("batch_id"),
            audit_log_id=reference.get("audit_log_id"),
            meta=reference.get("meta") or {},
        )
    raise ValueError(f"Unknown payroll commissions upload result: {command_id}")
