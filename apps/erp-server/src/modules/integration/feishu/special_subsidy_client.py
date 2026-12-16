"""只读飞书「专项补贴/奖金申请通道」审批适配器（闭环二 5.1）。

严格 1:1 对齐飞书实测表单结构：
- [textarea] 申请理由
- [radioV2] 申请类型（出差补贴 / 其他组织共建或兼任补贴 / 其他 / 历史 PMO方案入库奖）
- [radioV2] 补贴/奖金类型（一次性奖金/补贴 / 周期性（每月））
- [fieldList] 明细信息（工作号填补贴受益人）：
    * [contact] 工作号（multi: True，返回 open_id 列表；同时兼容兜底文本 MCE 工号）
    * [amount] 补贴金额（正数 Decimal）
    * [textarea] 备注
- [date] 首期补贴的发放月份（每月15日）
- [date] 预计最后一期发放时间
- [attachmentV2] 补充附件/截图

严禁在数据库事务或行锁内执行本模块的网络请求。
"""

from __future__ import annotations

import csv
import json
import re
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx
from django.conf import settings
from django.utils.dateparse import parse_date, parse_datetime
from django.views.decorators.debug import sensitive_variables

from .apps import approval_app, approval_app_for_id
from .oauth_client import TENANT_TOKEN_URL

SHANGHAI = ZoneInfo("Asia/Shanghai")
INSTANCE_URL = "https://open.feishu.cn/open-apis/approval/v4/instances/"
DEFAULT_SPECIAL_SUBSIDY_CODE = "21CE312F-EE90-4F32-9304-477E56D121E8"
_MCE_PATTERN = re.compile(r"\bMCE[0-9A-Za-z_-]{3,32}\b", re.IGNORECASE)
_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class SpecialSubsidyReadError(ValueError):
    def __init__(self, code: str = "special_subsidy_read_invalid", *, retryable: bool = False):
        self.code = code
        self.retryable = retryable
        super().__init__(code)


@dataclass(frozen=True)
class SpecialSubsidyBeneficiaryItem:
    detail_index: int
    beneficiary_index: int
    open_id: str
    employee_no_hint: str
    amount: Decimal
    remark: str
    user_id: str = ""


@dataclass(frozen=True)
class SpecialSubsidyApprovalInstance:
    approval_code: str
    instance_code: str
    serial_number: str
    feishu_status: str
    reverted: bool
    initiator_open_id: str
    approved_at: datetime | None
    reason: str
    application_type: str
    subsidy_kind: str  # "ONE_TIME" | "RECURRING"
    first_payout_month: date | None
    last_payout_month: date | None
    items: tuple[SpecialSubsidyBeneficiaryItem, ...] = field(default_factory=tuple)
    attachments: tuple[dict, ...] = field(default_factory=tuple)


def configured_special_subsidy_approval_codes() -> tuple[str, ...]:
    raw = getattr(settings, "FEISHU_SPECIAL_SUBSIDY_APPROVAL_CODES", None)
    if isinstance(raw, (list, tuple)):
        codes = [str(item).strip() for item in raw if str(item).strip()]
    elif isinstance(raw, str):
        codes = [item.strip() for item in raw.split(",") if item.strip()]
    else:
        codes = [DEFAULT_SPECIAL_SUBSIDY_CODE]
    return tuple(dict.fromkeys(codes))


def _identifier(value: object) -> str:
    if not isinstance(value, str) or not _ID_PATTERN.fullmatch(value):
        raise SpecialSubsidyReadError("special_subsidy_identifier_invalid")
    return value


def _extract_text(value: object) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (int, float, Decimal)):
        return str(value).strip()
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for key in ("text", "name", "label", "value"):
            if key in value and value[key] is not None:
                text = _extract_text(value[key])
                if text:
                    return text
        return ""
    if isinstance(value, list):
        parts = [_extract_text(item) for item in value]
        return " ".join(p for p in parts if p).strip()
    return ""


def _collect_radio_options(source: object) -> list[dict]:
    if isinstance(source, str) and source.strip():
        with suppress(ValueError, TypeError):
            source = json.loads(source)
    if isinstance(source, dict):
        if "options" in source or "option" in source:
            return _collect_radio_options(source.get("options") or source.get("option"))
        return [source]
    if isinstance(source, list):
        return [item for item in source if isinstance(item, dict)]
    return []


def _resolve_radio_label(control: dict) -> str:
    raw_value = control.get("value")
    if isinstance(raw_value, dict):
        for key in ("text", "label", "name"):
            if isinstance(raw_value.get(key), str) and raw_value[key].strip():
                return raw_value[key].strip()
        raw_key = raw_value.get("key") or raw_value.get("value")
    else:
        raw_key = raw_value

    options: list[dict] = []
    for source in (control.get("option"), control.get("options"), control.get("ext")):
        options.extend(_collect_radio_options(source))

    if options and raw_key is not None:
        key_str = str(raw_key).strip()
        for opt in options:
            if str(opt.get("value") or opt.get("key") or "").strip() == key_str:
                label = _extract_text(opt.get("text") or opt.get("label") or opt.get("name"))
                if label:
                    return label
    return _extract_text(raw_key)


def _parse_month_date(value: object) -> date | None:
    text = _extract_text(value)
    if not text:
        return None
    # 1. 兼容秒/毫秒时间戳（按北京时间取归属月）
    if text.isdigit() and len(text) in (10, 13):
        ts = int(text) / (1000 if len(text) == 13 else 1)
        return datetime.fromtimestamp(ts, UTC).astimezone(SHANGHAI).date().replace(day=1)
    # 2. 优先解析完整 ISO datetime（含时区如 2026-10-31T16:00:00Z -> 北京时间 2026-11-01）
    parsed_dt = parse_datetime(text)
    if parsed_dt is not None:
        if parsed_dt.tzinfo is not None:
            return parsed_dt.astimezone(SHANGHAI).date().replace(day=1)
        return parsed_dt.date().replace(day=1)
    # 3. 标准 YYYY-MM-DD 日期
    parsed_d = parse_date(text)
    if parsed_d is not None:
        return parsed_d.replace(day=1)
    # 4. 兼容 YYYY-MM / YYYY/MM / YYYY年MM月
    m = re.match(r"^(\d{4})[-/年](\d{1,2})(?:[-/月](\d{1,2}))?", text)
    if m:
        year, month = int(m.group(1)), int(m.group(2))
        if 1990 <= year <= 2100 and 1 <= month <= 12:
            return date(year, month, 1)
    return None


def _parse_decimal_amount(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    text = _extract_text(value).replace(",", "").replace("¥", "").replace("￥", "").strip()
    if not text:
        return None
    try:
        dec = Decimal(text)
    except InvalidOperation:
        return None
    if not dec.is_finite():
        return None
    return dec.quantize(Decimal("0.01"))


def _flatten_str_tokens(node: object) -> list[str]:
    if node is None or isinstance(node, bool):
        return []
    if isinstance(node, str):
        text = node.strip()
        if not text:
            return []
        if text.startswith("[") or text.startswith("{"):
            with suppress(ValueError, TypeError):
                return _flatten_str_tokens(json.loads(text))
        return [tok.strip() for tok in re.split(r"[,，;\s]+", text) if tok.strip()]
    if isinstance(node, list):
        out: list[str] = []
        for item in node:
            out.extend(_flatten_str_tokens(item))
        return out
    return []


def _extract_beneficiaries(control: dict) -> list[tuple[str, str, str]]:
    """解析 [contact] 工作号，返回 (open_id, user_id, employee_no_hint) 三元组列表。

    飞书 Approval v4 对 contact 控件会同时返回 open_ids 与 value（user_id 列表）：
    当 open_ids 非空时，严禁再将 value 当作额外受益人重复追加，仅按同位配对 user_id / MCE 工号。
    仅在 open_ids 为空时才回退解析 value / ext。
    """
    results: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str, str]] = set()

    def _add(open_id: str, user_id: str, emp_hint: str) -> None:
        key = (open_id.strip(), user_id.strip(), emp_hint.strip().upper())
        if (key[0] or key[1] or key[2]) and key not in seen:
            seen.add(key)
            results.append(key)

    def _walk(node: object) -> None:
        if node is None or isinstance(node, bool):
            return
        if isinstance(node, str):
            text = node.strip()
            if not text:
                return
            if text.startswith("[") or text.startswith("{"):
                with suppress(ValueError, TypeError):
                    _walk(json.loads(text))
                    return
            for token in re.split(r"[,，;\s]+", text):
                tok = token.strip()
                if not tok:
                    continue
                if tok.startswith("ou_"):
                    _add(tok, "", "")
                else:
                    mce = _MCE_PATTERN.search(tok)
                    if mce:
                        _add("", "", mce.group(0).upper())
                    elif control.get("type") == "contact" and _ID_PATTERN.fullmatch(tok):
                        _add("", tok, "")
            return
        if isinstance(node, dict):
            oid = str(node.get("open_id") or "").strip()
            uid = str(node.get("user_id") or "").strip()
            emp = ""
            for k in ("employee_no", "user_id", "code", "text", "name"):
                v = node.get(k)
                if isinstance(v, str):
                    m = _MCE_PATTERN.search(v)
                    if m:
                        emp = m.group(0).upper()
                        break
            if uid and _MCE_PATTERN.fullmatch(uid):
                emp = uid.upper()
                uid = ""
            if oid or uid or emp:
                _add(oid, uid, emp)
                return
            for k in ("open_ids", "value", "users", "items"):
                if k in node:
                    _walk(node[k])
            return
        if isinstance(node, list):
            for item in node:
                _walk(item)

    raw_open_ids = control.get("open_ids")
    open_id_tokens = [tok for tok in _flatten_str_tokens(raw_open_ids) if tok]
    if open_id_tokens:
        raw_val_tokens = _flatten_str_tokens(control.get("value"))
        paired = len(raw_val_tokens) == len(open_id_tokens)
        for idx, oid in enumerate(open_id_tokens):
            uid = ""
            emp = ""
            if paired:
                val_tok = raw_val_tokens[idx]
                mce = _MCE_PATTERN.search(val_tok)
                if mce:
                    emp = mce.group(0).upper()
                elif not val_tok.startswith("ou_") and _ID_PATTERN.fullmatch(val_tok):
                    uid = val_tok
            if oid.startswith("ou_"):
                _add(oid, uid, emp)
            else:
                mce = _MCE_PATTERN.search(oid)
                if mce:
                    _add("", uid, mce.group(0).upper())
                else:
                    _add(oid, uid, emp)
        return results

    _walk(control.get("value"))
    if not results and control.get("ext"):
        _walk(control.get("ext"))
    return results


def _parse_attachments(control: dict) -> list[dict]:
    values = control.get("value")
    if not isinstance(values, list):
        return []
    ext = control.get("ext", "")
    names: list[str] = []
    if isinstance(ext, str) and ext.strip():
        with suppress(csv.Error, StopIteration):
            names = next(csv.reader([ext], quotechar="'", skipinitialspace=True, strict=True))
    result: list[dict] = []
    for idx, _url in enumerate(values):
        name = names[idx].strip() if idx < len(names) and names[idx].strip() else f"附件-{idx + 1}"
        safe_name = re.sub(r"[\x00-\x1f\x7f/\\]", "_", name)[:255]
        result.append({"index": idx + 1, "name": safe_name})
    return result


def _parse_field_list_rows(control: dict) -> list[list[dict]]:
    raw = control.get("value")
    if isinstance(raw, str):
        with suppress(ValueError, TypeError):
            raw = json.loads(raw)
    if not isinstance(raw, list):
        return []
    rows: list[list[dict]] = []
    for entry in raw:
        if isinstance(entry, list):
            rows.append([c for c in entry if isinstance(c, dict)])
        elif isinstance(entry, dict) and isinstance(entry.get("value"), list):
            rows.append([c for c in entry["value"] if isinstance(c, dict)])
    return rows


def parse_special_subsidy_instance(
    data: dict, *, approval_code: str, instance_code: str
) -> SpecialSubsidyApprovalInstance:
    if not isinstance(data, dict):
        raise SpecialSubsidyReadError("special_subsidy_payload_invalid")
    status_raw = str(data.get("status") or "").strip().upper()
    if status_raw not in {"PENDING", "APPROVED", "REJECTED", "CANCELED", "DELETED"}:
        raise SpecialSubsidyReadError("special_subsidy_status_invalid")
    reverted = bool(data.get("reverted") is True)
    feishu_status = "REVERTED" if reverted else status_raw
    serial_number = str(data.get("serial_number") or "").strip()
    initiator_open_id = str(data.get("open_id") or data.get("user_id") or "").strip()

    approved_at: datetime | None = None
    end_time_raw = data.get("end_time")
    if end_time_raw not in (None, "", 0, "0"):
        with suppress(ValueError, TypeError, OverflowError, OSError):
            ts_ms = int(end_time_raw)
            if ts_ms > 0:
                approved_at = datetime.fromtimestamp(ts_ms / 1000, UTC)

    form_raw = data.get("form")
    controls: list[dict] = []
    if isinstance(form_raw, str) and form_raw.strip():
        try:
            parsed = json.loads(form_raw)
            if isinstance(parsed, list):
                controls = [c for c in parsed if isinstance(c, dict)]
        except (ValueError, TypeError):
            raise SpecialSubsidyReadError("special_subsidy_form_invalid") from None
    elif isinstance(form_raw, list):
        controls = [c for c in form_raw if isinstance(c, dict)]

    reason = ""
    application_type = ""
    subsidy_kind_label = ""
    first_payout_month: date | None = None
    last_payout_month: date | None = None
    attachments: list[dict] = []
    items: list[SpecialSubsidyBeneficiaryItem] = []

    for ctrl in controls:
        ctype = str(ctrl.get("type") or "").strip()
        cname = str(ctrl.get("name") or "").strip()

        if "申请理由" in cname or (ctype == "textarea" and not reason and "备注" not in cname):
            reason = _extract_text(ctrl.get("value"))
        elif "申请类型" in cname:
            application_type = _resolve_radio_label(ctrl)
        elif "补贴/奖金类型" in cname or ("补贴" in cname and "类型" in cname):
            subsidy_kind_label = _resolve_radio_label(ctrl)
        elif "首期" in cname and ("发放" in cname or "月份" in cname or ctype == "date"):
            first_payout_month = _parse_month_date(ctrl.get("value"))
        elif "最后一期" in cname and ("发放" in cname or "时间" in cname or ctype == "date"):
            last_payout_month = _parse_month_date(ctrl.get("value"))
        elif ctype == "attachmentV2" or "附件" in cname or "截图" in cname:
            attachments.extend(_parse_attachments(ctrl))
        elif ctype == "fieldList" or "明细信息" in cname:
            for d_idx, sub_controls in enumerate(_parse_field_list_rows(ctrl)):
                beneficiaries: list[tuple[str, str, str]] = []
                amount_val: Decimal | None = None
                remark_val = ""
                for sub in sub_controls:
                    stype = str(sub.get("type") or "").strip()
                    sname = str(sub.get("name") or "").strip()
                    if stype == "contact" or "工作号" in sname or "受益人" in sname:
                        beneficiaries.extend(_extract_beneficiaries(sub))
                    elif stype in {"amount", "number"} or "金额" in sname:
                        amount_val = _parse_decimal_amount(sub.get("value"))
                    elif stype in {"textarea", "input"} or "备注" in sname:
                        # 兜底：若工作号未配 contact 而备注或文本框里写了 MCE 工号，仅在备注提取说明
                        remark_val = _extract_text(sub.get("value"))
                if amount_val is None or amount_val <= 0:
                    continue
                if not beneficiaries:
                    items.append(
                        SpecialSubsidyBeneficiaryItem(
                            detail_index=d_idx,
                            beneficiary_index=0,
                            open_id="",
                            user_id="",
                            employee_no_hint="",
                            amount=amount_val,
                            remark=remark_val[:500],
                        )
                    )
                else:
                    for b_idx, (oid, uid, emp_hint) in enumerate(beneficiaries):
                        items.append(
                            SpecialSubsidyBeneficiaryItem(
                                detail_index=d_idx,
                                beneficiary_index=b_idx,
                                open_id=oid,
                                user_id=uid,
                                employee_no_hint=emp_hint,
                                amount=amount_val,
                                remark=remark_val[:500],
                            )
                        )

    subsidy_kind = "RECURRING" if "周期" in subsidy_kind_label else "ONE_TIME"

    return SpecialSubsidyApprovalInstance(
        approval_code=approval_code,
        instance_code=instance_code,
        serial_number=serial_number,
        feishu_status=feishu_status,
        reverted=reverted,
        initiator_open_id=initiator_open_id,
        approved_at=approved_at,
        reason=reason,
        application_type=application_type,
        subsidy_kind=subsidy_kind,
        first_payout_month=first_payout_month,
        last_payout_month=last_payout_month,
        items=tuple(items),
        attachments=tuple(attachments),
    )


class FeishuSpecialSubsidyClient:
    """只读访问飞书「专项补贴/奖金申请通道」审批实例列表与详情。"""

    def __init__(self, *, transport=None, app_id: str | None = None):
        self.transport = transport
        self.app = approval_app_for_id(app_id) if app_id is not None else approval_app()

    @sensitive_variables()
    def _json(self, client: httpx.Client, method: str, url: str, **kwargs) -> dict:
        try:
            response = client.request(method, url, **kwargs)
        except httpx.HTTPError:
            raise SpecialSubsidyReadError("special_subsidy_unavailable", retryable=True) from None
        if response.status_code == 429 or response.status_code >= 500:
            raise SpecialSubsidyReadError("special_subsidy_unavailable", retryable=True)
        if len(response.content) > 2 * 1024 * 1024:
            raise SpecialSubsidyReadError("special_subsidy_payload_too_large")
        try:
            body = response.json()
        except ValueError:
            raise SpecialSubsidyReadError("special_subsidy_payload_invalid") from None
        if (
            response.status_code != 200
            or not isinstance(body, dict)
            or type(body.get("code")) is not int
            or body["code"] != 0
        ):
            raise SpecialSubsidyReadError("special_subsidy_rejected")
        return body

    @sensitive_variables()
    def _token(self, client: httpx.Client) -> str:
        if not self.app.app_id or not self.app.app_secret:
            raise SpecialSubsidyReadError("special_subsidy_app_not_configured")
        token = self._json(
            client,
            "POST",
            TENANT_TOKEN_URL,
            json={"app_id": self.app.app_id, "app_secret": self.app.app_secret},
        ).get("tenant_access_token")
        if not isinstance(token, str) or not token or len(token) > 4096:
            raise SpecialSubsidyReadError("special_subsidy_token_invalid")
        return token

    @sensitive_variables()
    def list_and_fetch_instances(
        self,
        approval_codes: tuple[str, ...],
        *,
        start_time: datetime,
        end_time: datetime,
    ) -> list[SpecialSubsidyApprovalInstance]:
        if start_time.tzinfo is None or end_time.tzinfo is None or end_time <= start_time:
            raise SpecialSubsidyReadError("special_subsidy_window_invalid")
        if not approval_codes:
            raise SpecialSubsidyReadError("special_subsidy_codes_not_configured")
        validated_codes = tuple(_identifier(c) for c in approval_codes)

        results: list[SpecialSubsidyApprovalInstance] = []
        seen_instance_codes: set[str] = set()

        with httpx.Client(
            timeout=15, follow_redirects=False, trust_env=False, transport=self.transport
        ) as client:
            token = self._token(client)
            headers = {"Authorization": f"Bearer {token}"}

            for code in validated_codes:
                # 飞书审批 list 接口单次时间窗口最大 7 天，按 7 天自动切片翻页
                window_start = start_time
                while window_start < end_time:
                    window_end = min(window_start + timedelta(days=7), end_time)
                    page_token: str | None = None
                    while True:
                        params: dict[str, object] = {
                            "approval_code": code,
                            "start_time": str(int(window_start.timestamp() * 1000)),
                            "end_time": str(int(window_end.timestamp() * 1000)),
                            "page_size": 100,
                        }
                        if page_token:
                            params["page_token"] = page_token
                        data = self._json(
                            client,
                            "GET",
                            INSTANCE_URL.rstrip("/"),
                            headers=headers,
                            params=params,
                        ).get("data")
                        if not isinstance(data, dict):
                            raise SpecialSubsidyReadError("special_subsidy_payload_invalid")
                        inst_list = data.get("instance_code_list") or []
                        if not isinstance(inst_list, list):
                            raise SpecialSubsidyReadError("special_subsidy_payload_invalid")
                        for inst_code in inst_list:
                            cid = _identifier(inst_code)
                            if cid in seen_instance_codes:
                                continue
                            seen_instance_codes.add(cid)
                            detail_data = self._json(
                                client,
                                "GET",
                                INSTANCE_URL + quote(cid, safe=""),
                                headers=headers,
                                params={
                                    "locale": "zh-CN",
                                    "user_id_type": "open_id",
                                    # 扁平返回明细组 contact，确保提供 open_ids。
                                    "nested_mutable_group": "false",
                                },
                            ).get("data")
                            results.append(
                                parse_special_subsidy_instance(
                                    detail_data, approval_code=code, instance_code=cid
                                )
                            )
                        has_more = data.get("has_more") is True
                        next_token = data.get("page_token")
                        if (
                            not has_more
                            or not isinstance(next_token, str)
                            or next_token == page_token
                        ):
                            break
                        page_token = next_token
                    window_start = window_end
        return results
