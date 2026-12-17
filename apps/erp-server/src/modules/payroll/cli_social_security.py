"""MMOS 2.16.0 薪资体系一期闭环四（社保五险独立台账、两轮增减员与双模板对账）CLI 适配层。

覆盖全部 22 个 `/api/v1/payroll/social-security/*` 接口：
- 只读 scope `payroll:social-security:read` 纳入 RESTRICTED_READ_SCOPES，严禁泄露到 all:read；
- 所有写/上传/导出命令的 `result_reference` 仅保存非敏主键或审计 ID，
  绝不持久化身份证号明文、金额明细或 CSV 正文。
"""

from __future__ import annotations

from ninja.errors import HttpError
from pydantic import Field

from erp_server.business import NonEmpty, PositiveId, StrictSchema
from erp_server.cli_helpers import read_spec, upload_spec, write_spec
from erp_server.command_contracts import OperationSpec

from .schemas_social_security import (
    PersonSocialSecuritySummaryOut,
    SocialAlertsPushIn,
    SocialAlertsPushOut,
    SocialChangeTaskListOut,
    SocialChangeTaskOut,
    SocialCsvExportOut,
    SocialImportConfirmOut,
    SocialImportPreviewOut,
    SocialLedgerExportIn,
    SocialOverviewQuery,
    SocialPaymentsLedgerOut,
    SocialPaymentsLedgerQuery,
    SocialPersonOptionsQuery,
    SocialProfilesQuery,
    SocialReconcileIn,
    SocialReconcileOut,
    SocialReconciliationAlertOut,
    SocialSecurityOverviewOut,
    SocialSecurityPersonOptionsOut,
    SocialSecurityProfileListOut,
    SocialSecurityProfileOut,
    SocialSecurityProfileUpsertIn,
    SocialStopReminderQuery,
    SocialTaskExportIn,
    SocialTasksMergeNextMonthIn,
    SocialTasksMergeNextMonthOut,
    SocialTasksQuery,
    SocialTasksSyncIn,
    SocialTasksSyncOut,
    StopReminderOverviewOut,
    StopReminderPushIn,
    StopReminderPushOut,
)

_PREFIX = "/api/v1/payroll/"
_MAX_UPLOAD_BYTES = 15 * 1024 * 1024


class PersonSocialSummaryInput(StrictSchema):
    person_id: PositiveId


class SocialTaskSubmitCliInput(StrictSchema):
    task_id: PositiveId
    version: int = Field(ge=1)
    note: str = Field(default="", max_length=500)


class SocialTaskCompleteCliInput(StrictSchema):
    task_id: PositiveId
    version: int = Field(ge=1)
    receipt: NonEmpty = Field(max_length=500)
    effective_month: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}$")
    note: str = Field(default="", max_length=500)


class SocialTaskFailCliInput(StrictSchema):
    task_id: PositiveId
    version: int = Field(ge=1)
    failure_reason: NonEmpty = Field(max_length=500)
    note: str = Field(default="", max_length=500)


class SocialPaymentsPreviewCliInput(StrictSchema):
    payroll_entity_id: PositiveId
    default_month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    files: NonEmpty = Field(max_length=500)
    file_overrides_json: str = Field(default="", max_length=8000)


class SocialPaymentsConfirmCliInput(StrictSchema):
    payroll_entity_id: PositiveId
    default_month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    files: NonEmpty = Field(max_length=500)
    file_overrides_json: str = Field(default="", max_length=8000)
    note: str = Field(default="", max_length=500)


class SocialAlertResolveCliInput(StrictSchema):
    alert_id: PositiveId
    resolve_note: NonEmpty = Field(max_length=500)


SOCIAL_SECURITY_READ_SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "payroll.social-security.overview",
        "payroll:social-security:read",
        SocialOverviewQuery,
        SocialSecurityOverviewOut,
        f"GET {_PREFIX}social-security/overview",
        domain="payroll",
        group="payroll",
        title_zh="五险参保与对账月度总览",
    ),
    read_spec(
        "payroll.social-security.profiles.list",
        "payroll:social-security:read",
        SocialProfilesQuery,
        SocialSecurityProfileListOut,
        f"GET {_PREFIX}social-security/profiles",
        domain="payroll",
        group="payroll",
        title_zh="员工五险参保档案列表",
    ),
    read_spec(
        "payroll.social-security.profiles.person-options",
        "payroll:social-security:read",
        SocialPersonOptionsQuery,
        SocialSecurityPersonOptionsOut,
        f"GET {_PREFIX}social-security/profiles/person-options",
        domain="payroll",
        group="payroll",
        title_zh="五险档案可选员工列表",
    ),
    read_spec(
        "payroll.social-security.people.summary",
        "payroll:social-security:read",
        PersonSocialSummaryInput,
        PersonSocialSecuritySummaryOut,
        f"GET {_PREFIX}social-security/people/{{person_id}}/summary",
        domain="payroll",
        group="payroll",
        title_zh="员工详情页五险参保与近月实缴汇总",
    ),
    read_spec(
        "payroll.social-security.tasks.list",
        "payroll:social-security:read",
        SocialTasksQuery,
        SocialChangeTaskListOut,
        f"GET {_PREFIX}social-security/tasks",
        domain="payroll",
        group="payroll",
        title_zh="每月两轮五险增减员与回执任务列表",
    ),
    read_spec(
        "payroll.social-security.stop-reminders.list",
        "payroll:social-security:read",
        SocialStopReminderQuery,
        StopReminderOverviewOut,
        f"GET {_PREFIX}social-security/stop-reminders",
        domain="payroll",
        group="payroll",
        title_zh="当月倒数第3个工作日离职停保提醒清单",
    ),
    read_spec(
        "payroll.social-security.payments.ledger",
        "payroll:social-security:read",
        SocialPaymentsLedgerQuery,
        SocialPaymentsLedgerOut,
        f"GET {_PREFIX}social-security/payments/ledger",
        domain="payroll",
        group="payroll",
        title_zh="五险实缴月度台账、税票核验与5类预警查询",
    ),
)

SOCIAL_SECURITY_UPLOAD_SPECS: tuple[OperationSpec, ...] = (
    upload_spec(
        "payroll.social-security.tasks.complete",
        "payroll:social-security:write",
        SocialTaskCompleteCliInput,
        SocialChangeTaskOut,
        f"POST {_PREFIX}social-security/tasks/{{task_id}}/complete",
        domain="payroll",
        group="payroll",
        title_zh="上传五险办理回执凭证并确认办结",
        file_field="receipt",
        max_bytes=_MAX_UPLOAD_BYTES,
    ),
    upload_spec(
        "payroll.social-security.payments.preview",
        "payroll:social-security:write",
        SocialPaymentsPreviewCliInput,
        SocialImportPreviewOut,
        f"POST {_PREFIX}social-security/payments/preview",
        domain="payroll",
        group="payroll",
        title_zh="预检校验重庆16+10列或成都7列五险实缴表格",
        file_field="files",
        max_bytes=_MAX_UPLOAD_BYTES,
    ),
    upload_spec(
        "payroll.social-security.payments.confirm",
        "payroll:social-security:write",
        SocialPaymentsConfirmCliInput,
        SocialImportConfirmOut,
        f"POST {_PREFIX}social-security/payments/confirm",
        domain="payroll",
        group="payroll",
        title_zh="确认导入五险实缴明细与税票并触发智能对账",
        file_field="files",
        max_bytes=_MAX_UPLOAD_BYTES,
    ),
)

SOCIAL_SECURITY_WRITE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "payroll.social-security.profiles.save",
        "payroll:social-security:write",
        SocialSecurityProfileUpsertIn,
        SocialSecurityProfileOut,
        f"POST {_PREFIX}social-security/profiles/save",
        domain="payroll",
        group="payroll",
        title_zh="建档或维护员工五险参保档案与缴费基数",
    ),
    write_spec(
        "payroll.social-security.tasks.sync",
        "payroll:social-security:write",
        SocialTasksSyncIn,
        SocialTasksSyncOut,
        f"POST {_PREFIX}social-security/tasks/sync",
        domain="payroll",
        group="payroll",
        title_zh="按月幂等同步生成两轮五险增减员待办",
    ),
    write_spec(
        "payroll.social-security.tasks.merge-next-month",
        "payroll:social-security:write",
        SocialTasksMergeNextMonthIn,
        SocialTasksMergeNextMonthOut,
        f"POST {_PREFIX}social-security/tasks/merge-next-month",
        domain="payroll",
        group="payroll",
        title_zh="将下半月增员待办一键合并至次月上半月",
    ),
    write_spec(
        "payroll.social-security.tasks.submit",
        "payroll:social-security:write",
        SocialTaskSubmitCliInput,
        SocialChangeTaskOut,
        f"POST {_PREFIX}social-security/tasks/{{task_id}}/submit",
        domain="payroll",
        group="payroll",
        title_zh="标记五险增减员任务已提交社保系统",
    ),
    write_spec(
        "payroll.social-security.tasks.fail",
        "payroll:social-security:write",
        SocialTaskFailCliInput,
        SocialChangeTaskOut,
        f"POST {_PREFIX}social-security/tasks/{{task_id}}/fail",
        domain="payroll",
        group="payroll",
        title_zh="登记五险增减员办理失败原因",
    ),
    write_spec(
        "payroll.social-security.tasks.export",
        "payroll:social-security:export",
        SocialTaskExportIn,
        SocialCsvExportOut,
        f"POST {_PREFIX}social-security/tasks/export",
        domain="payroll",
        group="payroll",
        title_zh="受控导出标准五险增减员申报名单CSV",
    ),
    write_spec(
        "payroll.social-security.stop-reminders.push",
        "payroll:social-security:write",
        StopReminderPushIn,
        StopReminderPushOut,
        f"POST {_PREFIX}social-security/stop-reminders/push",
        domain="payroll",
        group="payroll",
        title_zh="推送倒数第3个工作日离职停保强预警通知",
    ),
    write_spec(
        "payroll.social-security.payments.reconcile",
        "payroll:social-security:write",
        SocialReconcileIn,
        SocialReconcileOut,
        f"POST {_PREFIX}social-security/payments/reconcile",
        domain="payroll",
        group="payroll",
        title_zh="重跑指定月份五险实缴汇总与5类智能对账",
    ),
    write_spec(
        "payroll.social-security.alerts.resolve",
        "payroll:social-security:write",
        SocialAlertResolveCliInput,
        SocialReconciliationAlertOut,
        f"POST {_PREFIX}social-security/alerts/{{alert_id}}/resolve",
        domain="payroll",
        group="payroll",
        title_zh="核验关闭五险对账预警",
    ),
    write_spec(
        "payroll.social-security.alerts.push",
        "payroll:social-security:write",
        SocialAlertsPushIn,
        SocialAlertsPushOut,
        f"POST {_PREFIX}social-security/alerts/push",
        domain="payroll",
        group="payroll",
        title_zh="推送五险对账异常站内通知",
    ),
    write_spec(
        "payroll.social-security.ledger.export",
        "payroll:social-security:export",
        SocialLedgerExportIn,
        SocialCsvExportOut,
        f"POST {_PREFIX}social-security/ledger/export",
        domain="payroll",
        group="payroll",
        title_zh="受控导出按人五险权威月度台账CSV",
    ),
    write_spec(
        "payroll.social-security.overdue-expenses.export",
        "payroll:social-security:export",
        SocialLedgerExportIn,
        SocialCsvExportOut,
        f"POST {_PREFIX}social-security/overdue-expenses/export",
        domain="payroll",
        group="payroll",
        title_zh="受控导出公司承担离职逾期社保费用台账CSV",
    ),
)

SOCIAL_SECURITY_READ_IDS = frozenset(spec.command_id for spec in SOCIAL_SECURITY_READ_SPECS)
SOCIAL_SECURITY_UPLOAD_IDS = frozenset(spec.command_id for spec in SOCIAL_SECURITY_UPLOAD_SPECS)
SOCIAL_SECURITY_WRITE_IDS = frozenset(spec.command_id for spec in SOCIAL_SECURITY_WRITE_SPECS)


def social_security_cli_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "payroll.social-security.overview":
        return services.social_security_overview(actor, **params)
    if command_id == "payroll.social-security.profiles.list":
        return services.list_social_security_profiles(actor, **params)
    if command_id == "payroll.social-security.profiles.person-options":
        return services.list_social_security_person_options(actor, **params)
    if command_id == "payroll.social-security.people.summary":
        return services.person_social_security_summary(actor, params["person_id"])
    if command_id == "payroll.social-security.tasks.list":
        return services.list_social_change_tasks(actor, **params)
    if command_id == "payroll.social-security.stop-reminders.list":
        return services.get_stop_insurance_reminders(actor, **params)
    if command_id == "payroll.social-security.payments.ledger":
        return services.get_social_payments_ledger(actor, **params)
    raise ValueError(f"Unknown payroll social-security read command: {command_id}")


def social_security_cli_write(actor, command_id: str, params: dict):
    from . import services

    if command_id == "payroll.social-security.profiles.save":
        out = services.upsert_social_security_profile(actor, **params)
        return {"profile_id": out["id"]}, out
    if command_id == "payroll.social-security.tasks.sync":
        out = services.sync_social_change_tasks(actor, **params)
        return {
            "month": out["month"],
            "created_count": out["created_count"],
            "existing_count": out["existing_count"],
            "first_half_created": out["first_half_created"],
            "second_half_created": out["second_half_created"],
            "remove_created": out["remove_created"],
            "entity_transfer_created": out["entity_transfer_created"],
        }, out
    if command_id == "payroll.social-security.tasks.merge-next-month":
        out = services.merge_second_half_tasks_to_next_month(actor, **params)
        return out, out
    if command_id == "payroll.social-security.tasks.submit":
        out = services.submit_social_change_task(actor, **params)
        return {"task_id": out["id"]}, out
    if command_id == "payroll.social-security.tasks.fail":
        out = services.fail_social_change_task(actor, **params)
        return {"task_id": out["id"]}, out
    if command_id == "payroll.social-security.tasks.export":
        out = services.export_social_change_tasks_csv(actor, **params)
        return {"audit_log_id": out["audit_log_id"]}, out
    if command_id == "payroll.social-security.stop-reminders.push":
        out = services.push_stop_insurance_reminders(actor, **params)
        return out, out
    if command_id == "payroll.social-security.payments.reconcile":
        out = services.reconcile_social_security_month(actor, **params)
        return out, out
    if command_id == "payroll.social-security.alerts.resolve":
        out = services.resolve_social_reconciliation_alert(actor, **params)
        return {"alert_id": out["id"]}, out
    if command_id == "payroll.social-security.alerts.push":
        out = services.push_social_reconciliation_alerts(actor, **params)
        return out, out
    if command_id == "payroll.social-security.ledger.export":
        out = services.export_social_monthly_ledger_csv(actor, **params)
        return {"audit_log_id": out["audit_log_id"]}, out
    if command_id == "payroll.social-security.overdue-expenses.export":
        out = services.export_social_overdue_expenses_csv(actor, **params)
        return {"audit_log_id": out["audit_log_id"]}, out
    raise ValueError(f"Unknown payroll social-security write command: {command_id}")


def social_security_cli_write_result(actor, command_id: str, reference: dict):
    from . import services
    from .use_cases.payroll_access import PERM_VIEW_SOCIAL_SECURITY, require_payroll_permission

    if command_id == "payroll.social-security.profiles.save":
        return services.get_social_security_profile(actor, reference["profile_id"])
    if command_id in {
        "payroll.social-security.tasks.sync",
        "payroll.social-security.tasks.merge-next-month",
        "payroll.social-security.stop-reminders.push",
        "payroll.social-security.payments.reconcile",
        "payroll.social-security.alerts.push",
    }:
        require_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY)
        return reference
    if command_id in {
        "payroll.social-security.tasks.submit",
        "payroll.social-security.tasks.fail",
    }:
        return services.get_social_change_task(actor, reference["task_id"])
    if command_id == "payroll.social-security.alerts.resolve":
        return services.get_social_reconciliation_alert(actor, reference["alert_id"])
    if command_id in {
        "payroll.social-security.tasks.export",
        "payroll.social-security.ledger.export",
        "payroll.social-security.overdue-expenses.export",
    }:
        return services.get_social_export_replay(actor, reference["audit_log_id"])
    raise ValueError(f"Unknown payroll social-security write result: {command_id}")


def social_security_cli_upload(actor, command_id: str, params: dict, *, upload):
    from . import services

    if command_id == "payroll.social-security.tasks.complete":
        out = services.complete_social_change_task(
            actor,
            task_id=params["task_id"],
            version=params["version"],
            upload=upload,
            effective_month=params.get("effective_month"),
            note=params.get("note", ""),
        )
        return {"task_id": out["id"]}, out

    raw_bytes = upload.read(_MAX_UPLOAD_BYTES + 1)
    if len(raw_bytes) > _MAX_UPLOAD_BYTES:
        raise HttpError(422, "上传文件大小不能超过 15MB")
    filename = getattr(upload, "name", None) or params.get("files") or "upload.xlsx"

    if command_id == "payroll.social-security.payments.preview":
        out = services.preview_social_payment_import(
            actor,
            payroll_entity_id=params["payroll_entity_id"],
            default_month=params["default_month"],
            files=[(filename, raw_bytes)],
            file_overrides_json=params.get("file_overrides_json", ""),
        )
        # 绝不向 assistant reference 落盘金额或个人明文，仅留非敏统计元数据
        ref = {
            "payroll_entity_id": out["payroll_entity_id"],
            "payroll_entity_name": out["payroll_entity_name"],
            "default_month": out["default_month"],
            "file_count": out["file_count"],
            "total_detail_rows": out["total_detail_rows"],
            "new_detail_rows": out["new_detail_rows"],
            "skipped_duplicate_rows": out["skipped_duplicate_rows"],
            "backpay_row_count": out["backpay_row_count"],
            "tax_receipt_count": out["tax_receipt_count"],
            "error_count": out["error_count"],
            "can_confirm": out["can_confirm"],
        }
        return ref, out

    if command_id == "payroll.social-security.payments.confirm":
        out = services.confirm_social_payment_import(
            actor,
            payroll_entity_id=params["payroll_entity_id"],
            default_month=params["default_month"],
            files=[(filename, raw_bytes)],
            file_overrides_json=params.get("file_overrides_json", ""),
            note=params.get("note", ""),
        )
        return {"batch_id": out["batch"]["id"], "audit_log_id": out["audit_log_id"]}, out

    raise ValueError(f"Unknown payroll social-security upload command: {command_id}")


def social_security_cli_upload_result(actor, command_id: str, reference: dict):
    from . import services
    from .use_cases.payroll_access import PERM_VIEW_SOCIAL_SECURITY, require_payroll_permission

    if command_id == "payroll.social-security.tasks.complete":
        return services.get_social_change_task(actor, reference["task_id"])
    if command_id == "payroll.social-security.payments.preview":
        require_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY)
        return {
            **reference,
            "personal_total": "0.00",
            "company_total": "0.00",
            "tax_receipt_total": "0.00",
            "files": [],
            "errors": [],
        }
    if command_id == "payroll.social-security.payments.confirm":
        return services.get_social_import_batch_replay(
            actor, reference["batch_id"], reference["audit_log_id"]
        )
    raise ValueError(f"Unknown payroll social-security upload result: {command_id}")
