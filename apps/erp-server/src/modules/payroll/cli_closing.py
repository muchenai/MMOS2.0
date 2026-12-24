from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError
from pydantic import Field

from erp_server.cli_helpers import UUID_IDEMPOTENCY_KEY_SCHEMA, facts_digest, read_spec, write_spec
from erp_server.command_contracts import SensitivePreview

from .schemas_closing import (
    CloseApprovalLink,
    CloseCollect,
    CloseLock,
    CloseMonth,
    CloseNoticeRetry,
    ClosePrepare,
    CloseReopen,
    CloseWaiver,
    ClosingReceipt,
    ClosingRevisionListOut,
    ClosingStatus,
    ClosingTrainingOptionsOut,
    ClosingWaiverCandidatesOut,
)
from .use_cases.payroll_access import require_payroll_permission
from .use_cases.salary_closing import LOCK, PREPARE, REOPEN, WAIVE

ROOT = "/api/v1/payroll/closing/"
PREFIX = "payroll.closing."
ACTIONS = {
    "retry-notice": (CloseNoticeRetry, "payroll.view_monthly_salary_trial", "补发本人更正通知"),
    "calculate": (ClosePrepare, PREPARE, "固化月薪试算"),
    "collect": (CloseCollect, PREPARE, "采集已核准的一期来源"),
    "approval-link": (
        CloseApprovalLink,
        (PREPARE, LOCK),
        "关联飞书审批单并在终审通过时自动归档",
    ),
    "tax-waiver": (CloseWaiver, WAIVE, "确认或撤销个税豁免"),
    "lock": (CloseLock, LOCK, "飞书终审后锁账"),
    "reopen": (CloseReopen, REOPEN, "反锁归档并发起更正"),
}


class CloseWaiverCandidatesIn(CloseMonth):
    keyword: str = Field(default="", max_length=100)


SPECS = (
    read_spec(
        PREFIX + "status",
        "payroll:closing:read",
        CloseMonth,
        ClosingStatus,
        "GET " + ROOT + "status",
        domain="payroll",
        group="payroll",
        title_zh="查看月薪归档状态与历史",
    ),
    read_spec(
        PREFIX + "revisions",
        "payroll:closing:read",
        CloseMonth,
        ClosingRevisionListOut,
        "GET " + ROOT + "revisions",
        domain="payroll",
        group="payroll",
        title_zh="查看月薪核对修改与操作记录",
    ),
    read_spec(
        PREFIX + "training-options",
        "payroll:closing:read",
        CloseMonth,
        ClosingTrainingOptionsOut,
        "GET " + ROOT + "training-options",
        domain="payroll",
        group="payroll",
        title_zh="查询当月可选已确认培训补贴记录",
    ),
    read_spec(
        PREFIX + "waiver-candidates",
        "payroll:closing:read",
        CloseWaiverCandidatesIn,
        ClosingWaiverCandidatesOut,
        "GET " + ROOT + "waiver-candidates",
        domain="payroll",
        group="payroll",
        title_zh="搜索当月可登记免扣个税的员工",
    ),
    *(
        write_spec(
            PREFIX + k,
            "payroll:closing:" + k,
            sc,
            ClosingReceipt,
            "POST " + ROOT + k,
            domain="payroll",
            group="payroll",
            title_zh=label,
            confirmation_mode="session" if k in ("lock", "reopen", "tax-waiver") else "none",
            idempotency_key_schema=UUID_IDEMPOTENCY_KEY_SCHEMA,
        )
        for k, (sc, _, label) in ACTIONS.items()
    ),
)


def cli_read(actor, command_id, params):
    from . import services

    if command_id == PREFIX + "revisions":
        return services.closing_revisions(actor, **params)
    if command_id == PREFIX + "training-options":
        return services.closing_training_options(actor, **params)
    if command_id == PREFIX + "waiver-candidates":
        return services.closing_waiver_candidates(actor, **params)
    return services.close_dashboard(actor, **params)


def _action(cmd):
    key = cmd.removeprefix(PREFIX)
    if key not in ACTIONS:
        raise PermissionDenied
    return key, ACTIONS[key]


def _run(actor, cmd, params, **extra):
    from . import services

    action, (schema, _, _) = _action(cmd)
    fn = {
        "retry-notice": services.retry_close_notice,
        "calculate": services.prepare_salary,
        "collect": services.collect_native_inputs,
        "approval-link": services.bind_salary_approval,
        "tax-waiver": services.set_tax_waiver,
        "lock": services.close_salary_month,
        "reopen": services.reopen_salary_month,
    }[action]
    out = fn(actor, **schema.model_validate(params).model_dump(), **extra)
    return {"receipt_id": out["receipt_id"]}, out


def cli_write(actor, command_id, params):
    if _action(command_id)[0] not in ("calculate", "collect", "retry-notice", "approval-link"):
        raise PermissionDenied
    return _run(actor, command_id, params)


def cli_write_result(actor, command_id, reference):
    from . import services

    return services.close_receipt(
        actor, id=reference["receipt_id"], permission=_action(command_id)[1][1]
    )


def cli_sensitive_authorize_plan(actor, command_id, params, bindings, impact):
    action, (_, permission, _) = _action(command_id)
    user = require_payroll_permission(actor, permission)
    if action == "lock":
        from .use_cases.salary_closing import _allow_operator

        _allow_operator(user)
    return {"ok": True}


def cli_sensitive_preview(actor, command_id, params, *, lock=False):
    from . import services

    k, (sc, perm, _) = _action(command_id)
    require_payroll_permission(actor, perm)
    data = sc.model_validate(params).model_dump(mode="json")
    state = services.close_dashboard(actor, month=data["month"])
    if k == "lock":
        from .use_cases.salary_closing import _allow_operator

        _allow_operator(actor)
    if (
        state["revision"] != data["expected_revision"]
        or (
            k == "lock"
            and (
                state["digest"] != data["digest"]
                or state["calculation_id"] != data["calculation_id"]
            )
        )
        or (
            k == "reopen"
            and (state["state"] != "LOCKED" or state["history"][0]["version"] != data["version"])
        )
    ):
        raise HttpError(409, "工资月或试算版本已更新")
    binding = {
        name: state[name]
        for name in ("state", "revision", "next_version", "calculation_id", "digest", "history")
    }
    return SensitivePreview(
        data,
        {"facts_digest": facts_digest(binding)},
        {"action": k, "month": data["month"], "revision": state["revision"]},
    )


def cli_sensitive_prepare(actor, command_id, params):
    from .models import PayrollCalculation, PayrollCloseVersion
    from .use_cases.salary_closing import _allow_operator, _verify

    k, (_, perm, _) = _action(command_id)
    require_payroll_permission(actor, perm)
    if k == "tax-waiver":
        return None
    if k == "lock":
        _allow_operator(actor)
        calc = PayrollCalculation.objects.filter(
            pk=params["calculation_id"],
            digest=params["digest"],
            draft__cycle__month=params["month"] + "-01",
        ).first()
    else:
        close = (
            PayrollCloseVersion.objects.filter(
                month=params["month"] + "-01", version=params["version"]
            )
            .select_related("calculation")
            .first()
        )
        calc = close.calculation if close else None
    if not calc:
        raise HttpError(409, "工资归档依据不存在")
    return _verify(actor, params["month"], calc, params["approval_ref"], k == "reopen")


def cli_sensitive_execute(actor, command_id, params, *, key, prepared):
    if str(params["idempotency_key"]) != str(key):
        raise HttpError(409, "领域幂等键不符")
    return _run(actor, command_id, params, **({"_proof": prepared} if prepared else {}))


cli_sensitive_result = cli_write_result
