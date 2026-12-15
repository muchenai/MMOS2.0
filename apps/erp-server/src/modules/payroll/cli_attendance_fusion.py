"""MMOS 2.16.0 薪资体系一期闭环三（双线考勤预检与融合）CLI 适配层。

覆盖全部 15 个 `/api/v1/payroll/attendance-fusion/*` 接口：
- 只读 scope `payroll:attendance-fusion:read` 纳入 RESTRICTED_READ_SCOPES，严禁泄露到 all:read；
- 写操作与导出命令的 `result_reference` 仅保存非敏主键、月份与审计 ID，绝不持久化 CSV 明文内容。
"""

from __future__ import annotations

from pydantic import Field

from erp_server.business import NonEmpty, PositiveId, StrictSchema
from erp_server.cli_helpers import read_spec, upload_spec, write_spec
from erp_server.command_contracts import OperationSpec

from .schemas_attendance_fusion import (
    AttendanceBaselineDiffOut,
    AttendanceBaselineDiffQuery,
    AttendanceBaselineFreezeIn,
    AttendanceCsvExportOut,
    AttendanceCycleOverviewOut,
    AttendanceCycleSealIn,
    AttendanceExportIn,
    AttendanceFusionBuildIn,
    AttendanceFusionMonthQuery,
    AttendanceFusionPageOut,
    AttendanceFusionRowOut,
    AttendanceFusionRowsQuery,
    AttendanceIssuesPushIn,
    AttendancePrecheckIssueResolveOut,
    AttendancePrecheckIssuesOut,
    AttendancePrecheckIssuesQuery,
    AttendancePrecheckRunIn,
    AttendancePushLogOut,
    FunctionalAttendanceRereadIn,
    FunctionalImportRowOut,
    FunctionalImportsOut,
)

_PREFIX = "/api/v1/payroll/"


class AttendanceFusionRowDetailInput(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    person_id: PositiveId


class AttendancePrecheckIssueResolveCommandInput(StrictSchema):
    issue_id: PositiveId
    resolution_note: NonEmpty = Field(max_length=500)


class FunctionalResignedImportUploadInput(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    file: NonEmpty = Field(max_length=500)
    note: str = Field(default="", max_length=500)


ATTENDANCE_FUSION_READ_SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "payroll.attendance-fusion.overview",
        "payroll:attendance-fusion:read",
        AttendanceFusionMonthQuery,
        AttendanceCycleOverviewOut,
        f"GET {_PREFIX}attendance-fusion/overview",
        domain="payroll",
        group="payroll",
        title_zh="双线考勤预检与融合总览",
    ),
    read_spec(
        "payroll.attendance-fusion.precheck.issues",
        "payroll:attendance-fusion:read",
        AttendancePrecheckIssuesQuery,
        AttendancePrecheckIssuesOut,
        f"GET {_PREFIX}attendance-fusion/precheck/issues",
        domain="payroll",
        group="payroll",
        title_zh="双线考勤新版8条预检异常清单",
    ),
    read_spec(
        "payroll.attendance-fusion.baseline.diff",
        "payroll:attendance-fusion:read",
        AttendanceBaselineDiffQuery,
        AttendanceBaselineDiffOut,
        f"GET {_PREFIX}attendance-fusion/baseline/diff",
        domain="payroll",
        group="payroll",
        title_zh="4-8日考勤初检基线差异对比",
    ),
    read_spec(
        "payroll.attendance-fusion.functional.imports",
        "payroll:attendance-fusion:read",
        AttendanceFusionMonthQuery,
        FunctionalImportsOut,
        f"GET {_PREFIX}attendance-fusion/functional/imports",
        domain="payroll",
        group="payroll",
        title_zh="职能线考勤重读与离职补导历史",
    ),
    read_spec(
        "payroll.attendance-fusion.rows.list",
        "payroll:attendance-fusion:read",
        AttendanceFusionRowsQuery,
        AttendanceFusionPageOut,
        f"GET {_PREFIX}attendance-fusion/rows",
        domain="payroll",
        group="payroll",
        title_zh="双线考勤融合标准底表列表",
    ),
    read_spec(
        "payroll.attendance-fusion.rows.detail",
        "payroll:attendance-fusion:read",
        AttendanceFusionRowDetailInput,
        AttendanceFusionRowOut,
        f"GET {_PREFIX}attendance-fusion/rows/{{person_id}}",
        domain="payroll",
        group="payroll",
        title_zh="员工双线考勤融合下钻明细",
    ),
)

ATTENDANCE_FUSION_WRITE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "payroll.attendance-fusion.precheck.run",
        "payroll:attendance-fusion:write",
        AttendancePrecheckRunIn,
        AttendancePrecheckIssuesOut,
        f"POST {_PREFIX}attendance-fusion/precheck/run",
        domain="payroll",
        group="payroll",
        title_zh="执行双线考勤新版8条预检与预警巡检",
    ),
    write_spec(
        "payroll.attendance-fusion.precheck.resolve",
        "payroll:attendance-fusion:write",
        AttendancePrecheckIssueResolveCommandInput,
        AttendancePrecheckIssueResolveOut,
        f"POST {_PREFIX}attendance-fusion/precheck/issues/{{issue_id}}/resolve",
        domain="payroll",
        group="payroll",
        title_zh="人工核验确认双线考勤预检异常",
    ),
    write_spec(
        "payroll.attendance-fusion.precheck.push",
        "payroll:attendance-fusion:write",
        AttendanceIssuesPushIn,
        AttendancePushLogOut,
        f"POST {_PREFIX}attendance-fusion/precheck/push",
        domain="payroll",
        group="payroll",
        title_zh="推送预检异常或转正预警至人事薪酬负责人",
    ),
    write_spec(
        "payroll.attendance-fusion.baseline.freeze",
        "payroll:attendance-fusion:write",
        AttendanceBaselineFreezeIn,
        AttendanceBaselineDiffOut,
        f"POST {_PREFIX}attendance-fusion/baseline/freeze",
        domain="payroll",
        group="payroll",
        title_zh="冻结4日考勤初检基线快照",
    ),
    write_spec(
        "payroll.attendance-fusion.verification.export",
        "payroll:attendance-fusion:write",
        AttendanceExportIn,
        AttendanceCsvExportOut,
        f"POST {_PREFIX}attendance-fusion/verification/export",
        domain="payroll",
        group="payroll",
        title_zh="导出月度考勤线下核对表",
    ),
    write_spec(
        "payroll.attendance-fusion.functional.reread",
        "payroll:attendance-fusion:write",
        FunctionalAttendanceRereadIn,
        FunctionalImportRowOut,
        f"POST {_PREFIX}attendance-fusion/functional/reread",
        domain="payroll",
        group="payroll",
        title_zh="按月手动重读职能线飞书考勤",
    ),
    write_spec(
        "payroll.attendance-fusion.build",
        "payroll:attendance-fusion:write",
        AttendanceFusionBuildIn,
        AttendanceCycleOverviewOut,
        f"POST {_PREFIX}attendance-fusion/build",
        domain="payroll",
        group="payroll",
        title_zh="生成当月双线考勤融合底表",
    ),
    write_spec(
        "payroll.attendance-fusion.seal",
        "payroll:attendance-fusion:write",
        AttendanceCycleSealIn,
        AttendanceCycleOverviewOut,
        f"POST {_PREFIX}attendance-fusion/seal",
        domain="payroll",
        group="payroll",
        title_zh="8日封口确认当月双线考勤",
    ),
    write_spec(
        "payroll.attendance-fusion.export",
        "payroll:attendance-fusion:export",
        AttendanceExportIn,
        AttendanceCsvExportOut,
        f"POST {_PREFIX}attendance-fusion/export",
        domain="payroll",
        group="payroll",
        title_zh="导出双线融合标准考勤底表",
    ),
)

ATTENDANCE_FUSION_UPLOAD_SPECS: tuple[OperationSpec, ...] = (
    upload_spec(
        "payroll.attendance-fusion.functional.resigned-import",
        "payroll:attendance-fusion:write",
        FunctionalResignedImportUploadInput,
        FunctionalImportRowOut,
        f"POST {_PREFIX}attendance-fusion/functional/resigned-import",
        domain="payroll",
        group="payroll",
        title_zh="上传补导历史离职人员飞书考勤表",
        file_field="file",
        max_bytes=10_485_760,
    ),
)

ATTENDANCE_FUSION_READ_IDS = frozenset(spec.command_id for spec in ATTENDANCE_FUSION_READ_SPECS)
ATTENDANCE_FUSION_WRITE_IDS = frozenset(spec.command_id for spec in ATTENDANCE_FUSION_WRITE_SPECS)
ATTENDANCE_FUSION_UPLOAD_IDS = frozenset(spec.command_id for spec in ATTENDANCE_FUSION_UPLOAD_SPECS)
_SPECS_BY_ID = {
    spec.command_id: spec
    for spec in (
        *ATTENDANCE_FUSION_READ_SPECS,
        *ATTENDANCE_FUSION_WRITE_SPECS,
        *ATTENDANCE_FUSION_UPLOAD_SPECS,
    )
}


def attendance_fusion_cli_read(actor, command_id: str, params: dict):
    from . import services

    spec = _SPECS_BY_ID[command_id]
    data = spec.input_schema.model_validate(params).model_dump()
    if command_id == "payroll.attendance-fusion.overview":
        return services.attendance_fusion_overview(actor, **data)
    if command_id == "payroll.attendance-fusion.precheck.issues":
        return services.list_attendance_precheck_issues(actor, **data)
    if command_id == "payroll.attendance-fusion.baseline.diff":
        return services.attendance_baseline_diff(actor, **data)
    if command_id == "payroll.attendance-fusion.functional.imports":
        return {"items": services.list_functional_attendance_imports(actor, **data)}
    if command_id == "payroll.attendance-fusion.rows.list":
        return services.list_attendance_fusion_rows(actor, **data)
    if command_id == "payroll.attendance-fusion.rows.detail":
        return services.attendance_fusion_row_detail(actor, **data)
    raise ValueError(f"Unknown payroll attendance fusion read command: {command_id}")


def attendance_fusion_cli_write(actor, command_id: str, params: dict):
    from . import services

    spec = _SPECS_BY_ID[command_id]
    data = spec.input_schema.model_validate(params).model_dump(exclude_unset=True)
    if command_id == "payroll.attendance-fusion.precheck.run":
        out = services.run_attendance_precheck(actor, **data)
        return {"month": out["month"]}, out
    if command_id == "payroll.attendance-fusion.precheck.resolve":
        out = services.resolve_attendance_precheck_issue(actor, **data)
        return {"issue_id": out["id"]}, out
    if command_id == "payroll.attendance-fusion.precheck.push":
        out = services.push_attendance_precheck_issues(actor, **data)
        return {"push_log_id": out["id"]}, out
    if command_id == "payroll.attendance-fusion.baseline.freeze":
        out = services.freeze_attendance_baseline(actor, **data)
        return {"month": out["month"]}, out
    if command_id == "payroll.attendance-fusion.verification.export":
        out = services.export_attendance_verification_sheet(actor, **data)
        return {"audit_log_id": out["audit_log_id"], "export_sha256": out["export_sha256"]}, out
    if command_id == "payroll.attendance-fusion.functional.reread":
        out = services.reread_functional_attendance(actor, **data)
        return {"import_id": out["id"]}, out
    if command_id == "payroll.attendance-fusion.build":
        out = services.build_attendance_fusion(actor, **data)
        return {"month": out["month"]}, out
    if command_id == "payroll.attendance-fusion.seal":
        out = services.seal_attendance_cycle(actor, **data)
        return {"month": out["month"]}, out
    if command_id == "payroll.attendance-fusion.export":
        out = services.export_attendance_fusion_csv(actor, **data)
        return {"audit_log_id": out["audit_log_id"], "export_sha256": out["export_sha256"]}, out
    raise ValueError(f"Unknown payroll attendance fusion write command: {command_id}")


def attendance_fusion_cli_write_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id == "payroll.attendance-fusion.precheck.run":
        return services.list_attendance_precheck_issues(actor, month=reference["month"])
    if command_id == "payroll.attendance-fusion.precheck.resolve":
        return services.get_attendance_precheck_issue_resolution(actor, reference["issue_id"])
    if command_id == "payroll.attendance-fusion.precheck.push":
        return services.get_attendance_push_log(actor, reference["push_log_id"])
    if command_id == "payroll.attendance-fusion.baseline.freeze":
        return services.attendance_baseline_diff(actor, month=reference["month"])
    if command_id in {
        "payroll.attendance-fusion.verification.export",
        "payroll.attendance-fusion.export",
    }:
        return services.attendance_export_audit_replay(
            actor, audit_log_id=reference["audit_log_id"]
        )
    if command_id == "payroll.attendance-fusion.functional.reread":
        return services.get_functional_attendance_import(actor, reference["import_id"])
    if command_id in {
        "payroll.attendance-fusion.build",
        "payroll.attendance-fusion.seal",
    }:
        return services.attendance_fusion_overview(actor, month=reference["month"])
    raise ValueError(f"Unknown payroll attendance fusion write result: {command_id}")


def attendance_fusion_cli_upload(actor, command_id: str, params: dict, *, upload):
    from . import services

    if command_id != "payroll.attendance-fusion.functional.resigned-import":
        raise ValueError(f"Unknown payroll attendance fusion upload command: {command_id}")
    month = str(params.get("month") or "").strip()
    note = str(params.get("note") or "").strip()
    raw_bytes = upload.read()
    out = services.import_resigned_functional_attendance(
        actor,
        month=month,
        filename=getattr(upload, "name", "resigned-attendance.xlsx") or "resigned-attendance.xlsx",
        raw_bytes=raw_bytes,
        note=note,
    )
    return {"import_id": out["id"]}, out


def attendance_fusion_cli_upload_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id != "payroll.attendance-fusion.functional.resigned-import":
        raise ValueError(f"Unknown payroll attendance fusion upload lookup: {command_id}")
    return services.get_functional_attendance_import(actor, reference["import_id"])
