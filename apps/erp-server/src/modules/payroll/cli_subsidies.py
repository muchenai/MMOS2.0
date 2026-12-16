"""MMOS 2.16.0 薪资体系一期闭环二（补贴资格台账与稳岗累计出勤引擎）CLI 适配层。

覆盖全部 24 个 `/api/v1/payroll/subsidies/*` 接口：
- 只读 scope `payroll:subsidies:read` 纳入 RESTRICTED_READ_SCOPES，严禁泄露到 all:read；
- 所有写操作/上传/导出命令的 `result_reference` 仅保存非敏主键、月份、策略键或审计 ID，
  绝不持久化 CSV 明文内容或敏感金额快照；重放结果与对应 output_schema 100% 严格匹配。
"""

from __future__ import annotations

from ninja.errors import HttpError
from pydantic import Field

from erp_server.business import NonEmpty, PositiveId, StrictSchema
from erp_server.cli_helpers import read_spec, upload_spec, write_spec
from erp_server.command_contracts import OperationSpec

from .schemas_subsidies import (
    ReferralBonusImportBatchOut,
    ReferralBonusListOut,
    ReferralBonusQuery,
    ReferralMasterSyncIn,
    ReferralMasterSyncOut,
    RetentionDetailQuery,
    RetentionListOut,
    RetentionOpeningBatchOut,
    RetentionPersonDetailOut,
    RetentionQuery,
    RetentionSyncMonthIn,
    RetentionSyncMonthOut,
    SpecialSubsidyListOut,
    SpecialSubsidyQuery,
    SpecialSubsidyRecordOut,
    SpecialSubsidySyncIn,
    SpecialSubsidySyncOut,
    SubsidyAnomaliesPushIn,
    SubsidyAnomalyOut,
    SubsidyCsvExportIn,
    SubsidyCsvExportOut,
    SubsidyEligibilityOut,
    SubsidyMonthQuery,
    SubsidyOverviewOut,
    SubsidyPoliciesOut,
    SubsidyPolicyOut,
    SubsidyPolicyUpdateIn,
    SubsidyPushLogOut,
    TrainingSubsidyListOut,
    TrainingSubsidyQuery,
)

_PREFIX = "/api/v1/payroll/"
_MAX_UPLOAD_BYTES = 10 * 1024 * 1024


class EmptyQueryInput(StrictSchema):
    pass


class SpecialSubsidyMonthlyCheckCommandInput(StrictSchema):
    record_id: PositiveId
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    eligible_to_receive: bool
    note: str = Field(default="", max_length=500)


class SubsidyAnomalyResolveCommandInput(StrictSchema):
    anomaly_id: PositiveId
    resolution_note: NonEmpty = Field(max_length=500)


class ReferralImportUploadInput(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    file: NonEmpty = Field(max_length=500)
    note: str = Field(default="", max_length=500)


class RetentionOpeningImportUploadInput(StrictSchema):
    cutoff_month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    file: NonEmpty = Field(max_length=500)
    note: str = Field(default="", max_length=500)


SUBSIDY_READ_SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "payroll.subsidies.overview",
        "payroll:subsidies:read",
        SubsidyMonthQuery,
        SubsidyOverviewOut,
        f"GET {_PREFIX}subsidies/overview",
        domain="payroll",
        group="payroll",
        title_zh="补贴资格台账与稳岗累计总览",
    ),
    read_spec(
        "payroll.subsidies.policies.list",
        "payroll:subsidies:read",
        EmptyQueryInput,
        SubsidyPoliciesOut,
        f"GET {_PREFIX}subsidies/policies",
        domain="payroll",
        group="payroll",
        title_zh="补贴标准与稳岗门槛配置查询",
    ),
    read_spec(
        "payroll.subsidies.special.list",
        "payroll:subsidies:read",
        SpecialSubsidyQuery,
        SpecialSubsidyListOut,
        f"GET {_PREFIX}subsidies/special",
        domain="payroll",
        group="payroll",
        title_zh="专项补贴台账（AK）查询",
    ),
    read_spec(
        "payroll.subsidies.referrals.list",
        "payroll:subsidies:read",
        ReferralBonusQuery,
        ReferralBonusListOut,
        f"GET {_PREFIX}subsidies/referrals",
        domain="payroll",
        group="payroll",
        title_zh="内推奖励独立子台账查询",
    ),
    read_spec(
        "payroll.subsidies.eligibility.list",
        "payroll:subsidies:read",
        SubsidyMonthQuery,
        SubsidyEligibilityOut,
        f"GET {_PREFIX}subsidies/eligibility",
        domain="payroll",
        group="payroll",
        title_zh="见习补贴（AP）与线下小语种通勤资格（AL）及异常清单",
    ),
    read_spec(
        "payroll.subsidies.retention.list",
        "payroll:subsidies:read",
        RetentionQuery,
        RetentionListOut,
        f"GET {_PREFIX}subsidies/retention",
        domain="payroll",
        group="payroll",
        title_zh="稳岗补贴50天累计出勤台账列表",
    ),
    read_spec(
        "payroll.subsidies.retention.detail",
        "payroll:subsidies:read",
        RetentionDetailQuery,
        RetentionPersonDetailOut,
        f"GET {_PREFIX}subsidies/retention/{{person_id}}",
        domain="payroll",
        group="payroll",
        title_zh="员工稳岗累计出勤按月下钻明细",
    ),
    read_spec(
        "payroll.subsidies.training.list",
        "payroll:subsidies:read",
        TrainingSubsidyQuery,
        TrainingSubsidyListOut,
        f"GET {_PREFIX}subsidies/training",
        domain="payroll",
        group="payroll",
        title_zh="培训补贴只读展示视图",
    ),
)

SUBSIDY_WRITE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "payroll.subsidies.policies.update",
        "payroll:subsidies:write",
        SubsidyPolicyUpdateIn,
        SubsidyPolicyOut,
        f"POST {_PREFIX}subsidies/policies/update",
        domain="payroll",
        group="payroll",
        title_zh="更新补贴标准或稳岗累计门槛配置",
    ),
    write_spec(
        "payroll.subsidies.special.sync",
        "payroll:subsidies:write",
        SpecialSubsidySyncIn,
        SpecialSubsidySyncOut,
        f"POST {_PREFIX}subsidies/special/sync",
        domain="payroll",
        group="payroll",
        title_zh="同步飞书专项补贴奖金申请审批",
    ),
    write_spec(
        "payroll.subsidies.special.monthly-check",
        "payroll:subsidies:write",
        SpecialSubsidyMonthlyCheckCommandInput,
        SpecialSubsidyRecordOut,
        f"POST {_PREFIX}subsidies/special/{{record_id}}/monthly-check",
        domain="payroll",
        group="payroll",
        title_zh="确认周期性专项补贴本月是否领取",
    ),
    write_spec(
        "payroll.subsidies.special.export",
        "payroll:subsidies:export",
        SubsidyCsvExportIn,
        SubsidyCsvExportOut,
        f"POST {_PREFIX}subsidies/special/export",
        domain="payroll",
        group="payroll",
        title_zh="受控导出专项补贴台账（AK）标准CSV",
    ),
    write_spec(
        "payroll.subsidies.referrals.sync-master",
        "payroll:subsidies:write",
        ReferralMasterSyncIn,
        ReferralMasterSyncOut,
        f"POST {_PREFIX}subsidies/referrals/sync-master",
        domain="payroll",
        group="payroll",
        title_zh="从人员主库同步内推奖励字段",
    ),
    write_spec(
        "payroll.subsidies.referrals.export",
        "payroll:subsidies:export",
        SubsidyCsvExportIn,
        SubsidyCsvExportOut,
        f"POST {_PREFIX}subsidies/referrals/export",
        domain="payroll",
        group="payroll",
        title_zh="受控导出内推奖励独立子台账标准CSV",
    ),
    write_spec(
        "payroll.subsidies.internship.export",
        "payroll:subsidies:export",
        SubsidyCsvExportIn,
        SubsidyCsvExportOut,
        f"POST {_PREFIX}subsidies/internship/export",
        domain="payroll",
        group="payroll",
        title_zh="受控导出见习补贴（AP）名单标准CSV",
    ),
    write_spec(
        "payroll.subsidies.commute.export",
        "payroll:subsidies:export",
        SubsidyCsvExportIn,
        SubsidyCsvExportOut,
        f"POST {_PREFIX}subsidies/commute/export",
        domain="payroll",
        group="payroll",
        title_zh="受控导出线下小语种通勤补贴（AL）名单标准CSV",
    ),
    write_spec(
        "payroll.subsidies.anomalies.scan",
        "payroll:subsidies:write",
        SubsidyMonthQuery,
        SubsidyEligibilityOut,
        f"POST {_PREFIX}subsidies/anomalies/scan",
        domain="payroll",
        group="payroll",
        title_zh="显式巡检并自动消警补贴资格岗位地点矛盾异常",
    ),
    write_spec(
        "payroll.subsidies.anomalies.push",
        "payroll:subsidies:write",
        SubsidyAnomaliesPushIn,
        SubsidyPushLogOut,
        f"POST {_PREFIX}subsidies/anomalies/push",
        domain="payroll",
        group="payroll",
        title_zh="推送补贴资格岗位地点矛盾异常至站内通知中心",
    ),
    write_spec(
        "payroll.subsidies.anomalies.resolve",
        "payroll:subsidies:write",
        SubsidyAnomalyResolveCommandInput,
        SubsidyAnomalyOut,
        f"POST {_PREFIX}subsidies/anomalies/{{anomaly_id}}/resolve",
        domain="payroll",
        group="payroll",
        title_zh="人工核正标记补贴资格异常",
    ),
    write_spec(
        "payroll.subsidies.retention.sync-month",
        "payroll:subsidies:write",
        RetentionSyncMonthIn,
        RetentionSyncMonthOut,
        f"POST {_PREFIX}subsidies/retention/sync-month",
        domain="payroll",
        group="payroll",
        title_zh="按月累加闭环三已封口出勤并执行稳岗达标次月入档",
    ),
    write_spec(
        "payroll.subsidies.retention.export",
        "payroll:subsidies:export",
        SubsidyCsvExportIn,
        SubsidyCsvExportOut,
        f"POST {_PREFIX}subsidies/retention/export",
        domain="payroll",
        group="payroll",
        title_zh="受控导出当月稳岗达标资格清单",
    ),
    write_spec(
        "payroll.subsidies.training.export",
        "payroll:subsidies:export",
        SubsidyCsvExportIn,
        SubsidyCsvExportOut,
        f"POST {_PREFIX}subsidies/training/export",
        domain="payroll",
        group="payroll",
        title_zh="受控导出培训补贴只读核对表",
    ),
)

SUBSIDY_UPLOAD_SPECS: tuple[OperationSpec, ...] = (
    upload_spec(
        "payroll.subsidies.referrals.import",
        "payroll:subsidies:write",
        ReferralImportUploadInput,
        ReferralBonusImportBatchOut,
        f"POST {_PREFIX}subsidies/referrals/import",
        domain="payroll",
        group="payroll",
        title_zh="批量导入招聘内推奖励底表",
        file_field="file",
        max_bytes=_MAX_UPLOAD_BYTES,
    ),
    upload_spec(
        "payroll.subsidies.retention.opening-import",
        "payroll:subsidies:write",
        RetentionOpeningImportUploadInput,
        RetentionOpeningBatchOut,
        f"POST {_PREFIX}subsidies/retention/opening-import",
        domain="payroll",
        group="payroll",
        title_zh="批量导入稳岗期初历史累计出勤天数",
        file_field="file",
        max_bytes=_MAX_UPLOAD_BYTES,
    ),
)

SUBSIDY_READ_IDS = frozenset(spec.command_id for spec in SUBSIDY_READ_SPECS)
SUBSIDY_WRITE_IDS = frozenset(spec.command_id for spec in SUBSIDY_WRITE_SPECS)
SUBSIDY_UPLOAD_IDS = frozenset(spec.command_id for spec in SUBSIDY_UPLOAD_SPECS)


def subsidies_cli_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "payroll.subsidies.overview":
        return services.subsidy_ledgers_overview(actor, **params)
    if command_id == "payroll.subsidies.policies.list":
        return services.list_subsidy_policies(actor)
    if command_id == "payroll.subsidies.special.list":
        return services.list_special_subsidies(actor, **params)
    if command_id == "payroll.subsidies.referrals.list":
        return services.list_referral_bonuses(actor, **params)
    if command_id == "payroll.subsidies.eligibility.list":
        return services.list_subsidy_eligibility(actor, **params)
    if command_id == "payroll.subsidies.retention.list":
        return services.list_retention_tenures(actor, **params)
    if command_id == "payroll.subsidies.retention.detail":
        return services.retention_person_detail(actor, person_id=params["person_id"])
    if command_id == "payroll.subsidies.training.list":
        return services.list_training_subsidies_readonly(actor, **params)
    raise ValueError(f"Unknown payroll subsidies read command: {command_id}")


def subsidies_cli_write(actor, command_id: str, params: dict):
    from . import services

    if command_id == "payroll.subsidies.policies.update":
        out = services.update_subsidy_policy(actor, **params)
        return {"policy_key": out["policy_key"]}, out
    if command_id == "payroll.subsidies.special.sync":
        out = services.sync_special_subsidy_approvals(actor, **params)
        return {"audit_log_id": out["audit_log_id"]}, out
    if command_id == "payroll.subsidies.special.monthly-check":
        out = services.confirm_special_subsidy_monthly_check(actor, **params)
        return {"record_id": out["id"], "month": params["month"]}, out
    if command_id == "payroll.subsidies.special.export":
        out = services.export_special_subsidies_csv(actor, **params)
        return {"audit_log_id": out["audit_log_id"]}, out
    if command_id == "payroll.subsidies.referrals.sync-master":
        out = services.sync_referral_bonuses_from_hr_master(actor, **params)
        return {"audit_log_id": out["audit_log_id"]}, out
    if command_id == "payroll.subsidies.referrals.export":
        out = services.export_referral_bonuses_csv(actor, **params)
        return {"audit_log_id": out["audit_log_id"]}, out
    if command_id == "payroll.subsidies.internship.export":
        out = services.export_internship_subsidies_csv(actor, **params)
        return {"audit_log_id": out["audit_log_id"]}, out
    if command_id == "payroll.subsidies.commute.export":
        out = services.export_commute_subsidies_csv(actor, **params)
        return {"audit_log_id": out["audit_log_id"]}, out
    if command_id == "payroll.subsidies.anomalies.scan":
        out = services.scan_subsidy_anomalies(actor, **params)
        return {"month": out["month"]}, out
    if command_id == "payroll.subsidies.anomalies.push":
        out = services.push_subsidy_anomalies(actor, **params)
        return {"push_log_id": out["id"]}, out
    if command_id == "payroll.subsidies.anomalies.resolve":
        out = services.resolve_subsidy_anomaly(actor, **params)
        return {"anomaly_id": out["id"]}, out
    if command_id == "payroll.subsidies.retention.sync-month":
        out = services.sync_retention_month(actor, **params)
        return {"audit_log_id": out["audit_log_id"]}, out
    if command_id == "payroll.subsidies.retention.export":
        out = services.export_retention_qualified_csv(actor, **params)
        return {"audit_log_id": out["audit_log_id"]}, out
    if command_id == "payroll.subsidies.training.export":
        out = services.export_training_subsidies_csv(actor, **params)
        return {"audit_log_id": out["audit_log_id"]}, out
    raise ValueError(f"Unknown payroll subsidies write command: {command_id}")


def subsidies_cli_write_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id == "payroll.subsidies.policies.update":
        return services.get_subsidy_policy(actor, reference["policy_key"])
    if command_id == "payroll.subsidies.special.sync":
        return services.get_special_sync_audit_replay(actor, reference["audit_log_id"])
    if command_id == "payroll.subsidies.special.monthly-check":
        return services.get_special_subsidy_record(
            actor, record_id=reference["record_id"], month=reference.get("month")
        )
    if command_id == "payroll.subsidies.referrals.sync-master":
        return services.get_referral_sync_audit_replay(actor, reference["audit_log_id"])
    if command_id == "payroll.subsidies.anomalies.scan":
        return services.list_subsidy_eligibility(actor, month=reference["month"])
    if command_id == "payroll.subsidies.anomalies.push":
        return services.get_subsidy_push_log(actor, reference["push_log_id"])
    if command_id == "payroll.subsidies.anomalies.resolve":
        return services.get_subsidy_anomaly(actor, reference["anomaly_id"])
    if command_id == "payroll.subsidies.retention.sync-month":
        return services.get_retention_sync_audit_replay(actor, reference["audit_log_id"])
    if command_id in {
        "payroll.subsidies.special.export",
        "payroll.subsidies.referrals.export",
        "payroll.subsidies.internship.export",
        "payroll.subsidies.commute.export",
        "payroll.subsidies.retention.export",
        "payroll.subsidies.training.export",
    }:
        return services.get_subsidy_export_audit_replay(actor, reference["audit_log_id"])
    raise ValueError(f"Unknown payroll subsidies write result: {command_id}")


def subsidies_cli_upload(actor, command_id: str, params: dict, *, upload):
    from . import services

    raw_bytes = upload.read(_MAX_UPLOAD_BYTES + 1)
    if len(raw_bytes) > _MAX_UPLOAD_BYTES:
        raise HttpError(422, "上传文件大小不能超过 10MB")
    filename = getattr(upload, "name", None) or params.get("file") or "upload.xlsx"
    if command_id == "payroll.subsidies.referrals.import":
        out = services.import_referral_bonuses_file(
            actor,
            month=params["month"],
            filename=filename,
            raw_bytes=raw_bytes,
            note=params.get("note", ""),
        )
        return {"batch_id": out["id"]}, out
    if command_id == "payroll.subsidies.retention.opening-import":
        out = services.import_retention_opening_days(
            actor,
            cutoff_month=params["cutoff_month"],
            filename=filename,
            raw_bytes=raw_bytes,
            note=params.get("note", ""),
        )
        return {"batch_id": out["id"]}, out
    raise ValueError(f"Unknown payroll subsidies upload command: {command_id}")


def subsidies_cli_upload_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id == "payroll.subsidies.referrals.import":
        return services.get_referral_import_batch(actor, reference["batch_id"])
    if command_id == "payroll.subsidies.retention.opening-import":
        return services.get_retention_opening_batch(actor, reference["batch_id"])
    raise ValueError(f"Unknown payroll subsidies upload result: {command_id}")
