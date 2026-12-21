"""财务/人事应用对固定薪资模板的终态读取。表单原文、凭据不离开适配器。"""

import json
import re
from datetime import UTC, datetime

from django.conf import settings
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from ..dto.finance_approval_source import FinanceApprovalSourceError
from .apps import business_app
from .finance_approval_client import FeishuFinanceApprovalClient


def payroll_notification_codes(domain, app_id, tenant) -> tuple[str, ...]:
    config = settings.PAYROLL_CLOSE_CONFIG.get("approval") or {}
    if not isinstance(config, dict) or config.get("callback_enabled") is not True:
        return ()
    if (config.get("application"), config.get("app_id"), config.get("tenant_key")) != (
        domain,
        app_id,
        tenant,
    ):
        return ()
    codes: list[str] = []
    for key in ("definition_code", "correction_code"):
        template = config.get(key)
        if (
            isinstance(template, str)
            and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", template)
            and template not in codes
        ):
            codes.append(template)
    return tuple(codes)


def payroll_notification_code(domain, app_id, tenant):
    codes = payroll_notification_codes(domain, app_id, tenant)
    return codes[0] if codes else None


class PayrollApprovalClient(FeishuFinanceApprovalClient):
    allowed_types = frozenset({"SALARY_CLOSE"})

    def __init__(self, approval_code, app, *, transport=None):
        super().__init__(definitions={"SALARY_CLOSE": approval_code}, transport=transport)
        self._app = app


@sensitive_variables()
def read_payroll_terminal_approval(
    instance_code, *, month, digest, correction=False, transport=None
):
    config = settings.PAYROLL_CLOSE_CONFIG.get("approval", {})
    if not isinstance(config, dict):
        raise HttpError(503, "未配置薪资审批模板")
    domain = config.get("application")
    tenant = config.get("tenant_key")
    template = config.get("correction_code" if correction else "definition_code")
    fields = (config.get("month_control"), config.get("digest_control"))
    if (
        domain not in ("hr", "finance")
        or not all(
            isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", v)
            for v in (tenant, template, *fields)
        )
        or fields[0] == fields[1]
    ):
        raise HttpError(503, "薪资审批应用、租户、模板或核对字段未配置")
    if correction and template == config.get("definition_code"):
        raise HttpError(503, "更正审批必须使用独立的核准模板")
    app = business_app(domain)
    allowed = (
        [settings.FEISHU_FINANCE_APPROVAL_TENANT_KEY]
        if domain == "finance"
        else settings.FEISHU_ALLOWED_TENANT_KEYS
    )
    if (
        not app.app_secret
        or not app.app_id
        or config.get("app_id") != app.app_id
        or tenant not in allowed
    ):
        raise HttpError(503, "薪资审批来源与已核准应用或租户不一致")
    try:
        raw = PayrollApprovalClient(template, app, transport=transport).fetch_instance(
            "SALARY_CLOSE", instance_code
        )
    except FinanceApprovalSourceError:
        raise HttpError(503, "未能从绑定的飞书应用核验当前审批实例") from None
    if raw.status != "APPROVED" or raw.reverted or not raw.end_time:
        raise HttpError(409, "飞书审批未终审通过或已撤销")
    controls = {f["id"]: f for f in json.loads(raw.form_json)}
    for control, expected in zip(fields, (month, digest), strict=True):
        entry = controls.get(control, {})
        if entry.get("type") not in ("input", "textarea", "text") or entry.get("value") != expected:
            raise HttpError(409, "飞书终审表单与当前工资月或试算指纹不一致")
    try:
        ended = datetime.fromtimestamp(raw.end_time / 1000, UTC)
    except (ValueError, OverflowError, OSError):
        raise HttpError(409, "终审时间无法核验") from None
    if ended > datetime.now(UTC) or (raw.start_time is not None and raw.end_time < raw.start_time):
        raise HttpError(409, "终审时间不在有效区间")
    return {
        "instance": raw.instance_code,
        "definition": template,
        "app_id": app.app_id,
        "tenant": tenant,
        "serial": raw.serial_number,
        "month": month,
        "digest": digest,
        "approved_at": ended.isoformat(),
    }
