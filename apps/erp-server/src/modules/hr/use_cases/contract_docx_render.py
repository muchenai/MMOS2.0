"""MMOS 2.18.0 合同 Word 模板安全体检、白名单变量字典、人民币大写、期限计算与 PDF 渲染底座。"""

from __future__ import annotations

import calendar
import contextlib
import hashlib
import html
import io
import logging
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import uuid4

from django.core.cache import cache
from docx import Document
from docxtpl import DocxTemplate
from jinja2 import exceptions as jinja_exceptions
from jinja2.sandbox import ImmutableSandboxedEnvironment
from pypdf import PdfReader

logger = logging.getLogger("modules.hr.contract_render")

MAX_DOCX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10MB
MAX_DOCX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024  # 50MB
MAX_DOCX_COMPRESSION_RATIO = 100.0
MAX_DOCX_ENTRIES = 1000
PREVIEW_CONCURRENCY_SLOTS = 2
PREVIEW_SLOT_TTL_SECONDS = 60
PREVIEW_CACHE_TTL_SECONDS = 600
LIBREOFFICE_TIMEOUT_SECONDS = 30

ZIP_MAGIC_PREFIX = b"PK\x03\x04"

# 严格仅允许纯中文/字母/数字/下划线变量名
_VALID_VAR_NAME_RE = re.compile(r"^[\u4e00-\u9fffA-Za-z0-9_]+$")
_JINJA_TAG_RE = re.compile(r"\{\%.*?\%\}", re.DOTALL)
_JINJA_EXPR_RE = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)
_DANGEROUS_EXPR_TOKENS_RE = re.compile(r"(__|\.|[\(\)\[\]\|+\-*/=<>!~:])")

DEPRECATED_VARIABLES: dict[str, str] = {
    "签署日期": (
        "请移除 {{签署日期}}，改为留空的 甲方签署日期： 与 乙方签署日期： 锚点，"
        "由法大大自动填充实际签署日期"
    ),
}

DEFAULT_SIGN_ANCHORS: dict[str, dict[str, Any]] = {
    "corp_seal": {
        "keyword": "甲方（公章）：",
        "match_mode": "all",
        "offset_x": 90,
        "offset_y": 0,
        "field_type": "corp_seal",
        "order_no": 2,
        "label": "企业公章",
    },
    "person_sign": {
        "keyword": "乙方（签字）：",
        "match_mode": "all",
        "offset_x": 90,
        "offset_y": 0,
        "field_type": "person_sign",
        "order_no": 1,
        "label": "员工签字",
    },
    "corp_date": {
        "keyword": "甲方签署日期：",
        "match_mode": "all",
        "offset_x": 95,
        "offset_y": 0,
        "field_type": "date_sign",
        "order_no": 2,
        "label": "甲方签署日期",
    },
    "person_date": {
        "keyword": "乙方签署日期：",
        "match_mode": "all",
        "offset_x": 95,
        "offset_y": 0,
        "field_type": "date_sign",
        "order_no": 1,
        "label": "乙方签署日期",
    },
}

DEFAULT_CROSS_PAGE_SEAL_CONFIG: dict[str, Any] = {
    "position_y_ratio": 0.5,
    "page_range": "all",
}

DEFAULT_TERM_CONFIG: dict[str, Any] = {
    "term_type": "fixed",
    "contract_years": 3,
    "probation_months": 3,
}


@dataclass(frozen=True)
class ContractVariableSpec:
    name: str
    group: str
    group_label: str
    source_type: str  # system | computed
    resolver_key: str
    description: str
    format_rule: str
    mock_value: str
    default_required: bool = True
    default_empty_display: str = ""


CONTRACT_VARIABLE_LIST: tuple[ContractVariableSpec, ...] = (
    # 甲方签约主体信息
    ContractVariableSpec(
        name="公司名称",
        group="company",
        group_label="签约主体（甲方）",
        source_type="system",
        resolver_key="company.name",
        description="按第 1.3 节确定的合同甲方全称",
        format_rule="缺失或不唯一拦截",
        mock_value="重庆沐晨人工智能科技有限公司",
    ),
    ContractVariableSpec(
        name="法定代表人",
        group="company",
        group_label="签约主体（甲方）",
        source_type="system",
        resolver_key="company.legal_representative",
        description="签约主体电子签配置中的法定代表人",
        format_rule="缺则拦截",
        mock_value="张明",
    ),
    ContractVariableSpec(
        name="公司注册地址",
        group="company",
        group_label="签约主体（甲方）",
        source_type="system",
        resolver_key="company.registered_address",
        description="签约主体电子签配置中的公司注册地址",
        format_rule="缺则拦截",
        mock_value="重庆市渝北区两江新区示例路 88 号",
    ),
    ContractVariableSpec(
        name="公司联系电话",
        group="company",
        group_label="签约主体（甲方）",
        source_type="system",
        resolver_key="company.contact_phone",
        description="签约主体电子签配置中的企业联系电话",
        format_rule="选填",
        mock_value="023-60000000",
        default_required=False,
    ),
    # 乙方员工基础与证件信息
    ContractVariableSpec(
        name="员工姓名",
        group="person",
        group_label="员工信息（乙方）",
        source_type="system",
        resolver_key="person.name",
        description="内部员工姓名（或已核验外部人员姓名）",
        format_rule="必填",
        mock_value="示例员工",
    ),
    ContractVariableSpec(
        name="员工编号",
        group="person",
        group_label="员工信息（乙方）",
        source_type="system",
        resolver_key="person.employee_no",
        description="内部员工编号（或已核验外部人员编号）",
        format_rule="按模板必填校验",
        mock_value="MCE00009999",
    ),
    ContractVariableSpec(
        name="手机号",
        group="person",
        group_label="员工信息（乙方）",
        source_type="system",
        resolver_key="person.mobile",
        description="入职资料表已核验手机号或人员档案手机号",
        format_rule="必填，缺则拦截",
        mock_value="13800138000",
    ),
    ContractVariableSpec(
        name="身份证号",
        group="person",
        group_label="员工信息（乙方）",
        source_type="system",
        resolver_key="person.id_number",
        description="已核验入职资料或人员证件档案身份证号",
        format_rule="必填，缺则拦截",
        mock_value="50010119980101001X",
    ),
    ContractVariableSpec(
        name="通讯地址",
        group="person",
        group_label="员工信息（乙方）",
        source_type="system",
        resolver_key="person.address",
        description="已核验入职资料或人员档案通讯地址",
        format_rule="必填，缺则拦截",
        mock_value="重庆市渝北区示例街道 100 号",
    ),
    ContractVariableSpec(
        name="岗位名称",
        group="assignment",
        group_label="任职与岗位",
        source_type="system",
        resolver_key="assignment.position_name",
        description="人员当前或拟入职岗位名称",
        format_rule="必填",
        mock_value="数据标注工程师",
    ),
    ContractVariableSpec(
        name="所属部门",
        group="assignment",
        group_label="任职与岗位",
        source_type="system",
        resolver_key="assignment.department_name",
        description="人员当前或拟入职部门名称",
        format_rule="必填",
        mock_value="数据交付部",
    ),
    ContractVariableSpec(
        name="工作地点",
        group="assignment",
        group_label="任职与岗位",
        source_type="system",
        resolver_key="assignment.work_location",
        description="工作地点档案名称（回退文本工作地点）",
        format_rule="必填",
        mock_value="重庆-汉国中心",
    ),
    ContractVariableSpec(
        name="入职日期",
        group="term",
        group_label="合同期限与试用期",
        source_type="system",
        resolver_key="person.hire_date",
        description="人员入职日期（入职准备页确认值）",
        format_rule="YYYY年MM月DD日",
        mock_value="2026年12月15日",
    ),
    # 合同期限与试用期
    ContractVariableSpec(
        name="合同年限",
        group="term",
        group_label="合同期限与试用期",
        source_type="computed",
        resolver_key="term.contract_years",
        description="取模板默认期限配置（发前人事可修改）",
        format_rule="整数或 1 位小数",
        mock_value="3",
    ),
    ContractVariableSpec(
        name="合同开始日期",
        group="term",
        group_label="合同期限与试用期",
        source_type="computed",
        resolver_key="term.start_date",
        description="入职取培训开始日，续签默认原合同到期次日",
        format_rule="YYYY年MM月DD日，缺失时严禁补系统时间",
        mock_value="2026年12月15日",
    ),
    ContractVariableSpec(
        name="合同结束日期",
        group="term",
        group_label="合同期限与试用期",
        source_type="computed",
        resolver_key="term.end_date",
        description="固定期限按 add_years(合同开始日期, 合同年限) 减 1 天；无固定期限留空",
        format_rule="YYYY年MM月DD日，覆盖闰年边界",
        mock_value="2029年12月14日",
        default_required=False,
    ),
    ContractVariableSpec(
        name="试用期月数",
        group="term",
        group_label="合同期限与试用期",
        source_type="computed",
        resolver_key="term.probation_months",
        description="模板默认值经规则/留任抵扣与人事核对后的试用期月数",
        format_rule="免试用输出 /",
        mock_value="3",
        default_empty_display="/",
    ),
    ContractVariableSpec(
        name="试用期开始日期",
        group="term",
        group_label="合同期限与试用期",
        source_type="computed",
        resolver_key="term.probation_start_date",
        description="有试用期时从合同开始日计算，免试用不生成日期",
        format_rule="YYYY年MM月DD日，免试用输出 /",
        mock_value="2026年12月15日",
        default_required=False,
        default_empty_display="/",
    ),
    ContractVariableSpec(
        name="试用期结束日期",
        group="term",
        group_label="合同期限与试用期",
        source_type="computed",
        resolver_key="term.probation_end_date",
        description="有试用期时为合同开始日加约定月数减 1 天，免试用不生成日期",
        format_rule="YYYY年MM月DD日，免试用输出 /",
        mock_value="2027年03月14日",
        default_required=False,
        default_empty_display="/",
    ),
    # 薪酬与用工勾选
    ContractVariableSpec(
        name="转正基本工资",
        group="compensation",
        group_label="薪酬与用工方式",
        source_type="computed",
        resolver_key="compensation.regular_total",
        description="入职取通过的 Offer 转正 P+A+M；续签按续签单薪资快照",
        format_rule="金额到分，整数去 .00",
        mock_value="8500",
    ),
    ContractVariableSpec(
        name="转正基本工资大写",
        group="compensation",
        group_label="薪酬与用工方式",
        source_type="computed",
        resolver_key="compensation.regular_total_upper",
        description="对转正基本工资自动调用人民币财务大写转换器",
        format_rule="如 8500 -> 捌仟伍佰元整",
        mock_value="捌仟伍佰元整",
        default_required=False,
    ),
    ContractVariableSpec(
        name="试用期基本工资",
        group="compensation",
        group_label="薪酬与用工方式",
        source_type="computed",
        resolver_key="compensation.probation_total",
        description="入职取通过的 Offer 试用期 P+A+M，独立计算",
        format_rule="金额到分，整数去 .00",
        mock_value="6800",
    ),
    ContractVariableSpec(
        name="试用期基本工资大写",
        group="compensation",
        group_label="薪酬与用工方式",
        source_type="computed",
        resolver_key="compensation.probation_total_upper",
        description="对试用期基本工资自动调用人民币财务大写转换器",
        format_rule="如 6800 -> 陆仟捌佰元整",
        mock_value="陆仟捌佰元整",
    ),
    ContractVariableSpec(
        name="P基础底薪",
        group="compensation",
        group_label="薪酬与用工方式",
        source_type="system",
        resolver_key="compensation.p_amount",
        description="Offer 审批表转正基础底薪（P）清洗后数值",
        format_rule="源表为空或 / 时默认输出 0",
        mock_value="7000",
        default_empty_display="0",
    ),
    ContractVariableSpec(
        name="A能力补贴",
        group="compensation",
        group_label="薪酬与用工方式",
        source_type="system",
        resolver_key="compensation.a_amount",
        description="Offer 审批表转正能力补贴（A）清洗后数值",
        format_rule="源表为空或 / 时默认输出 0（支持配置为 /）",
        mock_value="0",
        default_empty_display="0",
    ),
    ContractVariableSpec(
        name="M管理责任补贴",
        group="compensation",
        group_label="薪酬与用工方式",
        source_type="system",
        resolver_key="compensation.m_amount",
        description="Offer 审批表转正管理责任补贴（M）清洗后数值",
        format_rule="源表为空或 / 时默认输出 0（支持配置为 /）",
        mock_value="1500",
        default_empty_display="0",
    ),
    ContractVariableSpec(
        name="日薪",
        group="compensation",
        group_label="薪酬与用工方式",
        source_type="system",
        resolver_key="compensation.daily_rate",
        description="实习生/兼职按日薪计薪时的日薪标准",
        format_rule="金额到分，整数去 .00",
        mock_value="150",
        default_required=False,
    ),
    ContractVariableSpec(
        name="时薪",
        group="compensation",
        group_label="薪酬与用工方式",
        source_type="system",
        resolver_key="compensation.hourly_rate",
        description="按时薪计薪时的时薪标准",
        format_rule="金额到分，整数去 .00",
        mock_value="30",
        default_required=False,
    ),
    ContractVariableSpec(
        name="全职勾选",
        group="compensation",
        group_label="薪酬与用工方式",
        source_type="computed",
        resolver_key="employment.check_full_time",
        description="按用工类型自动输出 ☑ 或 ☐",
        format_rule="固定字符 ☑ / ☐",
        mock_value="☑",
    ),
    ContractVariableSpec(
        name="实习勾选",
        group="compensation",
        group_label="薪酬与用工方式",
        source_type="computed",
        resolver_key="employment.check_intern",
        description="按用工类型自动输出 ☑ 或 ☐",
        format_rule="固定字符 ☑ / ☐",
        mock_value="☐",
    ),
    ContractVariableSpec(
        name="兼职勾选",
        group="compensation",
        group_label="薪酬与用工方式",
        source_type="computed",
        resolver_key="employment.check_part_time",
        description="按用工类型自动输出 ☑ 或 ☐",
        format_rule="固定字符 ☑ / ☐",
        mock_value="☐",
    ),
    ContractVariableSpec(
        name="劳务勾选",
        group="compensation",
        group_label="薪酬与用工方式",
        source_type="computed",
        resolver_key="employment.check_labor_service",
        description="按用工类型自动输出 ☑ 或 ☐",
        format_rule="固定字符 ☑ / ☐",
        mock_value="☐",
    ),
)

CONTRACT_VARIABLE_REGISTRY: dict[str, ContractVariableSpec] = {
    spec.name: spec for spec in CONTRACT_VARIABLE_LIST
}


class ContractRenderError(RuntimeError):
    """Structured render / validation failure without leaking PII."""

    def __init__(self, code: str, message: str, *, details: list[str] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or []


@dataclass
class TemplateInspectionResult:
    ok: bool
    file_sha256: str
    declared_variables: list[str]
    detected_anchors: dict[str, int]
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    suggested_field_mappings: list[dict[str, Any]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 人民币财务大写转换器
# ---------------------------------------------------------------------------

_RMB_DIGITS = "零壹贰叁肆伍陆柒捌玖"
_RMB_SMALL_UNITS = ("", "拾", "佰", "仟")
_RMB_BIG_UNITS = ("", "万", "亿", "兆")


def _convert_four_digit_section(section: int) -> str:
    """Convert 0 < section <= 9999 into Chinese financial uppercase."""

    parts: list[str] = []
    zero_pending = False
    for unit_idx in range(3, -1, -1):
        divisor = 10**unit_idx
        digit = (section // divisor) % 10
        if digit == 0:
            if parts:
                zero_pending = True
        else:
            if zero_pending:
                parts.append("零")
                zero_pending = False
            parts.append(_RMB_DIGITS[digit] + _RMB_SMALL_UNITS[unit_idx])
    return "".join(parts)


def amount_to_rmb_upper(amount: Decimal | str | int | float) -> str:
    """Convert a non-negative monetary amount (up to 2 decimal places) to Chinese financial text.

    Examples:
        6800 -> 陆仟捌佰元整
        6850.5 -> 陆仟捌佰伍拾元伍角
        10010.05 -> 壹万零壹拾元零伍分
        0 -> 零元整
    """

    try:
        dec = Decimal(str(amount).strip())
    except (InvalidOperation, ValueError, AttributeError) as exc:
        raise ValueError("金额格式无效，无法转换为人民币大写") from exc
    if not dec.is_finite() or dec < 0:
        raise ValueError("金额必须为非负有效数字")

    quantized = dec.quantize(Decimal("0.01"))
    total_fen = int((quantized * 100).to_integral_value())
    yuan = total_fen // 100
    jiao = (total_fen % 100) // 10
    fen = total_fen % 10

    if yuan == 0:
        if jiao == 0 and fen == 0:
            return "零元整"
        yuan_str = ""
    else:
        sections: list[int] = []
        rem = yuan
        while rem > 0:
            sections.append(rem % 10000)
            rem //= 10000
        if len(sections) > len(_RMB_BIG_UNITS):
            raise ValueError("金额超出人民币大写支持范围")

        buf: list[str] = []
        need_zero = False
        for idx in range(len(sections) - 1, -1, -1):
            sec = sections[idx]
            if sec == 0:
                if buf:
                    need_zero = True
                continue
            if buf and (need_zero or sec < 1000):
                buf.append("零")
            buf.append(_convert_four_digit_section(sec) + _RMB_BIG_UNITS[idx])
            need_zero = False
        yuan_str = "".join(buf) + "元"

    if jiao == 0 and fen == 0:
        return yuan_str + "整"
    if jiao > 0 and fen == 0:
        return yuan_str + f"{_RMB_DIGITS[jiao]}角"
    if jiao == 0 and fen > 0:
        prefix = (yuan_str + "零") if yuan_str else ""
        return prefix + f"{_RMB_DIGITS[fen]}分"
    return yuan_str + f"{_RMB_DIGITS[jiao]}角{_RMB_DIGITS[fen]}分"


def format_decimal_compact(value: Decimal | str | int | float) -> str:
    """Format money with up to 2 decimal places, stripping trailing .00."""

    dec = Decimal(str(value).strip()).quantize(Decimal("0.01"))
    if dec == dec.to_integral_value():
        return str(dec.to_integral_value())
    text = f"{dec:.2f}".rstrip("0").rstrip(".")
    return text


def format_cn_date(value: date | None) -> str:
    if value is None:
        return ""
    return f"{value.year}年{value.month:02d}月{value.day:02d}日"


# ---------------------------------------------------------------------------
# 固定期限与试用期计算器（覆盖闰年边界）
# ---------------------------------------------------------------------------


def _add_calendar_months(start: date, months: int) -> date:
    if months < 0:
        raise ValueError("月数不能为负数")
    zero_based = (start.month - 1) + months
    year = start.year + zero_based // 12
    month = (zero_based % 12) + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def add_months_minus_one_day(
    start_date: date,
    months: int | Decimal | None,
) -> date | None:
    """Return add_months(start_date, months) - 1 day, or None when probation/term is empty or 0."""

    if months is None:
        return None
    dec = Decimal(str(months))
    if dec <= 0:
        return None
    whole_months = int(dec.to_integral_value())
    if dec != Decimal(whole_months):
        raise ValueError("试用期月数仅支持非负整数")
    return _add_calendar_months(start_date, whole_months) - timedelta(days=1)


def add_years_minus_one_day(
    start_date: date,
    years: int | float | Decimal | None,
) -> date | None:
    """Return add_years(start_date, years) - 1 day, handling leap years and half-year values.

    For open-ended contracts (years is None), returns None.
    """

    if years is None:
        return None
    dec = Decimal(str(years))
    if dec <= 0:
        raise ValueError("合同年限必须大于 0")
    # Support integer or 1-decimal years that map cleanly to months (e.g., 1.5 -> 18 months).
    months_dec = dec * Decimal("12")
    whole_months = int(months_dec.to_integral_value())
    if months_dec == Decimal(whole_months):
        return _add_calendar_months(start_date, whole_months) - timedelta(days=1)
    # Fallback for unusual 1-decimal years such as 0.1 -> approximate days (rare).
    approx_days = int((dec * Decimal("365")).to_integral_value())
    return start_date + timedelta(days=max(1, approx_days) - 1)


def compute_contract_term_dates(
    *,
    start_date: date,
    contract_years: int | float | Decimal | None,
    probation_months: int | Decimal | None,
    term_type: str = "fixed",
) -> dict[str, Any]:
    """Calculate contract end date & probation range according to 2.18.0 Section 4.2/4.4."""

    is_open_ended = term_type == "open_ended" or contract_years is None
    contract_end_date = (
        None if is_open_ended else add_years_minus_one_day(start_date, contract_years)
    )

    no_probation = probation_months is None or Decimal(str(probation_months)) <= 0
    if no_probation:
        probation_start_date = None
        probation_end_date = None
        probation_display = "/"
    else:
        probation_start_date = start_date
        probation_end_date = add_months_minus_one_day(start_date, probation_months)
        probation_display = format_decimal_compact(probation_months)

    return {
        "term_type": "open_ended" if is_open_ended else "fixed",
        "contract_start_date": start_date,
        "contract_end_date": contract_end_date,
        "probation_months": None if no_probation else int(Decimal(str(probation_months))),
        "probation_months_display": probation_display,
        "probation_start_date": probation_start_date,
        "probation_end_date": probation_end_date,
    }


# ---------------------------------------------------------------------------
# 文件头、防 ZIP 炸弹、占位符防 SSTI、锚点扫描体检
# ---------------------------------------------------------------------------


def normalize_sign_anchors(raw_anchors: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    source = raw_anchors if isinstance(raw_anchors, dict) else {}
    for key, defaults in DEFAULT_SIGN_ANCHORS.items():
        override = source.get(key) if isinstance(source.get(key), dict) else {}
        keyword = str(override.get("keyword") or defaults["keyword"]).strip()
        if not keyword:
            keyword = defaults["keyword"]
        merged[key] = {
            **defaults,
            **override,
            "keyword": keyword,
        }
    return merged


def validate_docx_archive(raw_bytes: bytes, file_name: str) -> str:
    """Validate .docx extension, ZIP magic, macro exclusion, and ZIP-bomb bounds."""

    clean_name = (file_name or "").strip()
    lower_name = clean_name.lower()
    if lower_name.endswith(".docm"):
        raise ContractRenderError(
            "MACRO_FILE_FORBIDDEN", "禁止上传含宏的 .docm 文件，请另存为标准 .docx 后上传"
        )
    if not lower_name.endswith(".docx"):
        raise ContractRenderError("INVALID_FILE_EXTENSION", "仅支持上传 .docx 格式的 Word 合同模板")
    if not raw_bytes:
        raise ContractRenderError("EMPTY_FILE", "上传的 Word 文件为空")
    if len(raw_bytes) > MAX_DOCX_UPLOAD_BYTES:
        raise ContractRenderError("FILE_TOO_LARGE", "Word 模板文件不能超过 10MB")
    if not raw_bytes.startswith(ZIP_MAGIC_PREFIX):
        raise ContractRenderError("INVALID_ZIP_MAGIC", "文件头校验失败，不是有效的 .docx 压缩文档")

    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_DOCX_ENTRIES:
                raise ContractRenderError(
                    "ZIP_BOMB_ENTRIES_LIMIT",
                    f"文档压缩条目数超过 {MAX_DOCX_ENTRIES} 项安全上限，已拦截",
                )
            names = {info.filename for info in infos}
            if "word/document.xml" not in names:
                raise ContractRenderError(
                    "MISSING_DOCUMENT_XML", "缺少 word/document.xml，不是合法的 Word 文档"
                )
            total_uncompressed = 0
            for info in infos:
                lower_member = info.filename.lower()
                if "vbaproject" in lower_member:
                    raise ContractRenderError(
                        "MACRO_CONTENT_FORBIDDEN",
                        "检测到文档包含 VBA 宏组件（vbaProject.bin），已拒绝上传",
                    )
                total_uncompressed += max(0, int(info.file_size))
                if total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
                    raise ContractRenderError(
                        "ZIP_BOMB_UNCOMPRESSED_LIMIT",
                        "文档解压后体积超过 50MB 安全上限，已拦截",
                    )
            ratio = total_uncompressed / max(1, len(raw_bytes))
            if ratio > MAX_DOCX_COMPRESSION_RATIO:
                raise ContractRenderError(
                    "ZIP_BOMB_RATIO_LIMIT",
                    "文档压缩比异常（超过 100 倍安全上限），疑似压缩炸弹已拦截",
                )
    except ContractRenderError:
        raise
    except zipfile.BadZipFile:
        raise ContractRenderError(
            "CORRUPTED_DOCX", "Word 文件已损坏，无法作为有效压缩包读取"
        ) from None

    return hashlib.sha256(raw_bytes).hexdigest()


def _extract_docx_all_text(raw_bytes: bytes) -> str:
    """Extract readable plain text from paragraphs, nested tables, headers and footers."""

    doc = Document(io.BytesIO(raw_bytes))
    chunks: list[str] = []

    def _walk_table(table) -> None:
        for row in table.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    if p.text:
                        chunks.append(p.text)
                for nested in cell.tables:
                    _walk_table(nested)

    for p in doc.paragraphs:
        if p.text:
            chunks.append(p.text)
    for table in doc.tables:
        _walk_table(table)
    for section in doc.sections:
        for container in (
            section.header,
            section.footer,
            section.first_page_header,
            section.first_page_footer,
            section.even_page_header,
            section.even_page_footer,
        ):
            if container is None:
                continue
            for p in container.paragraphs:
                if p.text:
                    chunks.append(p.text)
            for table in container.tables:
                _walk_table(table)
    return "\n".join(chunks)


def _extract_xml_texts(raw_bytes: bytes) -> list[str]:
    """Read raw word/*.xml entries to detect SSTI payloads hidden in XML."""

    texts: list[str] = []
    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
        for info in zf.infolist():
            name = info.filename.lower()
            if name.startswith("word/") and name.endswith(".xml"):
                try:
                    content = zf.read(info.filename).decode("utf-8", errors="ignore")
                except Exception:
                    continue
                texts.append(content)
    return texts


def _strip_xml_tags(xml_text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", xml_text))


def _build_suggested_field_mappings(
    declared_variables: list[str],
    existing_mappings: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    by_var: dict[str, dict[str, Any]] = {}
    for item in existing_mappings or []:
        if isinstance(item, dict) and isinstance(item.get("var"), str):
            by_var[item["var"].strip()] = dict(item)

    result: list[dict[str, Any]] = []
    for var_name in declared_variables:
        existing = by_var.get(var_name)
        spec = CONTRACT_VARIABLE_REGISTRY.get(var_name)
        if spec is not None:
            result.append(
                {
                    "var": var_name,
                    "source": (existing or {}).get("source") or spec.source_type,
                    "resolver_key": (existing or {}).get("resolver_key") or spec.resolver_key,
                    "required": bool(
                        existing.get("required")
                        if existing is not None and "required" in existing
                        else spec.default_required
                    ),
                    "default_value": str((existing or {}).get("default_value") or ""),
                    "empty_display": str(
                        (existing or {}).get("empty_display")
                        if existing is not None and "empty_display" in existing
                        else spec.default_empty_display
                    ),
                    "format": str((existing or {}).get("format") or spec.format_rule),
                }
            )
        elif existing is not None:
            result.append(
                {
                    "var": var_name,
                    "source": str(existing.get("source") or "manual"),
                    "resolver_key": str(existing.get("resolver_key") or ""),
                    "required": bool(existing.get("required", True)),
                    "default_value": str(existing.get("default_value") or ""),
                    "empty_display": str(existing.get("empty_display") or ""),
                    "format": str(existing.get("format") or ""),
                }
            )
    return result


def inspect_contract_docx(
    raw_bytes: bytes,
    file_name: str,
    *,
    sign_anchors: dict[str, Any] | None = None,
    field_mappings: list[dict[str, Any]] | None = None,
) -> TemplateInspectionResult:
    """Run full 2.18.0 Section 5.1 security, variable whitelist, and anchor checks on a .docx."""

    file_sha256 = validate_docx_archive(raw_bytes, file_name)
    errors: list[str] = []
    warnings: list[str] = []

    manual_vars = {
        str(item.get("var", "")).strip()
        for item in (field_mappings or [])
        if isinstance(item, dict) and str(item.get("source", "")).strip() == "manual"
    }

    # 1. XML + 纯文本层 SSTI 控制流与非法表达式扫描
    xml_entries = _extract_xml_texts(raw_bytes)
    stripped_xml_all = "\n".join(_strip_xml_tags(entry) for entry in xml_entries)
    try:
        plain_text = _extract_docx_all_text(raw_bytes)
    except Exception as exc:
        raise ContractRenderError("CORRUPTED_DOCX", "无法解析 Word 文档正文内容") from exc

    scan_surfaces = [stripped_xml_all, plain_text]
    for surface in scan_surfaces:
        if _JINJA_TAG_RE.search(surface):
            errors.append("检测到禁止使用的模板控制流标签（{% ... %}），合同模板仅允许纯变量占位符")
            break

    bad_expressions: list[str] = []
    extracted_from_text: set[str] = set()
    for surface in scan_surfaces:
        for match in _JINJA_EXPR_RE.finditer(surface):
            raw_expr = match.group(1).strip()
            if not raw_expr:
                bad_expressions.append("{{}}")
                continue
            if _DANGEROUS_EXPR_TOKENS_RE.search(raw_expr) or not _VALID_VAR_NAME_RE.match(raw_expr):
                if raw_expr not in bad_expressions:
                    bad_expressions.append(raw_expr)
            else:
                extracted_from_text.add(raw_expr)

    if bad_expressions:
        sample = "、".join(f"{{{{{expr}}}}}" for expr in bad_expressions[:5])
        errors.append(f"检测到非法模板表达式（禁止属性访问、双下划线、函数调用或运算符）：{sample}")

    # 2. docxtpl + ImmutableSandboxedEnvironment 提取全部未定义变量
    sandbox_env = ImmutableSandboxedEnvironment()
    docxtpl_vars: set[str] = set()
    try:
        tpl = DocxTemplate(io.BytesIO(raw_bytes))
        raw_vars = tpl.get_undeclared_template_variables(jinja_env=sandbox_env)
        for v in raw_vars:
            docxtpl_vars.add(str(v).strip())
    except jinja_exceptions.TemplateSyntaxError:
        errors.append("Word 模板占位符存在语法错误，请检查 {{变量名}} 成对闭合且无非法控制语句")
    except Exception as exc:
        raise ContractRenderError("DOCX_PARSE_FAILED", "解析 Word 模板占位符失败") from exc

    all_vars = sorted(v for v in (docxtpl_vars | extracted_from_text) if v)

    # 3. 显式废弃变量与白名单校验
    for var_name in all_vars:
        if var_name in DEPRECATED_VARIABLES:
            errors.append(DEPRECATED_VARIABLES[var_name])
            continue
        if not _VALID_VAR_NAME_RE.match(var_name):
            errors.append(f"占位符 {{{{{var_name}}}}} 命名不合法，仅允许中文、字母、数字与下划线")
            continue
        if var_name not in CONTRACT_VARIABLE_REGISTRY and var_name not in manual_vars:
            errors.append(
                f"未注册的占位符 {{{{{var_name}}}}}：请修正为白名单变量，"
                "或在字段映射中显式声明为发送前手填"
            )

    # 4. 签章与日期锚点扫描
    anchors = normalize_sign_anchors(sign_anchors)
    detected_anchors: dict[str, int] = {}
    for anchor_key, cfg in anchors.items():
        keyword = cfg["keyword"]
        count = plain_text.count(keyword)
        detected_anchors[anchor_key] = count
        if count < 1:
            label = cfg.get("label") or anchor_key
            errors.append(f"缺少必需的签章/日期锚点「{keyword}」（{label}），请补充后再发布")

    suggested_mappings = _build_suggested_field_mappings(all_vars, field_mappings)
    return TemplateInspectionResult(
        ok=len(errors) == 0,
        file_sha256=file_sha256,
        declared_variables=all_vars,
        detected_anchors=detected_anchors,
        errors=errors,
        warnings=warnings,
        suggested_field_mappings=suggested_mappings,
    )


# ---------------------------------------------------------------------------
# Mock 上下文、docxtpl 渲染与 LibreOffice 无头转 PDF 封装
# ---------------------------------------------------------------------------


def build_mock_render_context(
    *,
    declared_variables: list[str] | None = None,
    field_mappings: list[dict[str, Any]] | None = None,
    overrides: dict[str, Any] | None = None,
) -> dict[str, str]:
    context: dict[str, str] = {spec.name: spec.mock_value for spec in CONTRACT_VARIABLE_LIST}
    for mapping in field_mappings or []:
        if not isinstance(mapping, dict):
            continue
        var_name = str(mapping.get("var", "")).strip()
        if not var_name:
            continue
        if var_name not in context:
            default_val = str(mapping.get("default_value") or "").strip()
            context[var_name] = default_val or f"[示例-{var_name}]"
    for var_name in declared_variables or []:
        if var_name not in context:
            context[var_name] = f"[示例-{var_name}]"
    for key, val in (overrides or {}).items():
        if isinstance(key, str) and key.strip() and val is not None:
            context[key.strip()] = str(val)
    return context


def render_docx_bytes(source_bytes: bytes, context: dict[str, Any]) -> bytes:
    """Fill a validated .docx template using docxtpl + ImmutableSandboxedEnvironment."""

    sandbox_env = ImmutableSandboxedEnvironment()
    try:
        tpl = DocxTemplate(io.BytesIO(source_bytes))
        tpl.render(context, jinja_env=sandbox_env)
        buf = io.BytesIO()
        tpl.save(buf)
        return buf.getvalue()
    except Exception as exc:
        logger.warning("contract_docx_render_failed error=%s", type(exc).__name__)
        raise ContractRenderError(
            "DOCX_RENDER_FAILED", "Word 模板填词渲染失败，请检查占位符格式"
        ) from exc


def _find_libreoffice_binary() -> str | None:
    for candidate in ("soffice", "libreoffice"):
        found = shutil.which(candidate)
        if found:
            return found
    return None


def _run_libreoffice_convert(
    docx_bytes: bytes,
    *,
    timeout_seconds: int = LIBREOFFICE_TIMEOUT_SECONDS,
) -> bytes:
    """Convert .docx bytes to PDF bytes inside an isolated per-invocation temp directory."""

    binary = _find_libreoffice_binary()
    if not binary:
        raise ContractRenderError(
            "LIBREOFFICE_UNAVAILABLE",
            "当前运行环境未安装 LibreOffice 无头渲染组件，暂无法生成 PDF 预览",
        )

    base_tmp = Path(tempfile.gettempdir()) / "mmos-contract-render"
    work_dir = base_tmp / uuid4().hex
    profile_dir = work_dir / "lo_profile"
    input_path = work_dir / "contract.docx"
    output_path = work_dir / "contract.pdf"

    try:
        profile_dir.mkdir(parents=True, exist_ok=True)
        input_path.write_bytes(docx_bytes)
        profile_uri = profile_dir.resolve().as_uri()
        cmd = [
            binary,
            f"-env:UserInstallation={profile_uri}",
            "--headless",
            "--nologo",
            "--nofirststartwizard",
            "--norestore",
            "--convert-to",
            "pdf",
            "--outdir",
            str(work_dir),
            str(input_path),
        ]
        cache_dir = work_dir / "cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        popen_kwargs: dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "env": {
                **os.environ,
                "HOME": str(work_dir),
                "XDG_CONFIG_HOME": str(profile_dir),
                "XDG_CACHE_HOME": str(cache_dir),
            },
        }
        if os.name != "nt":
            popen_kwargs["start_new_session"] = True
        try:
            proc = subprocess.Popen(cmd, **popen_kwargs)
        except OSError as exc:
            raise ContractRenderError(
                "RENDER_PROCESS_START_FAILED", "LibreOffice 渲染进程启动失败，请检查渲染服务"
            ) from exc
        try:
            _, _ = proc.communicate(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            if os.name != "nt":
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
            proc.communicate()
            logger.warning("contract_pdf_convert_timeout timeout_s=%s", timeout_seconds)
            raise ContractRenderError(
                "PDF_CONVERT_TIMEOUT", "PDF 渲染超时（超过 30 秒），请简化模板后重试"
            ) from None

        if proc.returncode != 0 or not output_path.is_file():
            logger.warning("contract_pdf_convert_failed returncode=%s", proc.returncode)
            raise ContractRenderError(
                "PDF_CONVERT_FAILED", "LibreOffice 转换 PDF 失败，请检查模板排版与字体"
            )
        try:
            return output_path.read_bytes()
        except OSError as exc:
            raise ContractRenderError(
                "RENDER_TEMP_IO_FAILED", "PDF 渲染临时文件读取失败，请检查渲染服务临时目录"
            ) from exc
    except OSError as exc:
        raise ContractRenderError(
            "RENDER_TEMP_IO_FAILED", "PDF 渲染临时文件准备失败，请检查渲染服务临时目录"
        ) from exc
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def inspect_pdf_metrics(pdf_bytes: bytes) -> tuple[int, tuple[float, float]]:
    """Read PDF page count and first-page (width, height) via pypdf."""

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        page_count = len(reader.pages)
        if page_count < 1:
            raise ContractRenderError("INVALID_PDF", "生成的 PDF 无有效页面")
        box = reader.pages[0].mediabox
        return page_count, (float(box.width), float(box.height))
    except ContractRenderError:
        raise
    except Exception as exc:
        raise ContractRenderError("INVALID_PDF", "生成的 PDF 文件结构无效") from exc


def convert_docx_to_pdf(
    docx_bytes: bytes,
    *,
    converter=None,
    timeout_seconds: int = LIBREOFFICE_TIMEOUT_SECONDS,
) -> tuple[bytes, int, tuple[float, float]]:
    """Convert .docx bytes to PDF and return (pdf_bytes, page_count, (page_width, page_height))."""

    convert_fn = converter or _run_libreoffice_convert
    pdf_bytes = convert_fn(docx_bytes, timeout_seconds=timeout_seconds)
    page_count, page_size = inspect_pdf_metrics(pdf_bytes)
    return pdf_bytes, page_count, page_size


def _acquire_preview_slot(wait_seconds: float = 2.0) -> str | None:
    deadline = time.monotonic() + wait_seconds
    while True:
        for idx in range(PREVIEW_CONCURRENCY_SLOTS):
            key = f"mmos:contract_preview:slot:{idx}"
            if cache.add(key, "1", timeout=PREVIEW_SLOT_TTL_SECONDS):
                return key
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.1)


def _release_preview_slot(slot_key: str | None) -> None:
    if slot_key:
        cache.delete(slot_key)


def render_preview_pdf_cached(
    *,
    source_bytes: bytes,
    context: dict[str, Any],
    cache_fingerprint: str | None = None,
    converter=None,
    timeout_seconds: int = LIBREOFFICE_TIMEOUT_SECONDS,
) -> tuple[bytes, int, tuple[float, float], bool]:
    """Render preview PDF with 2-slot concurrency limit and 10-minute cache."""

    cache_key = f"mmos:contract_preview:pdf:{cache_fingerprint}" if cache_fingerprint else None
    if cache_key:
        cached = cache.get(cache_key)
        if isinstance(cached, dict) and isinstance(cached.get("pdf_bytes"), (bytes, bytearray)):
            return (
                bytes(cached["pdf_bytes"]),
                int(cached["page_count"]),
                (float(cached["page_width"]), float(cached["page_height"])),
                True,
            )

    slot_key = _acquire_preview_slot()
    if slot_key is None:
        raise ContractRenderError(
            "PREVIEW_BUSY", "当前 PDF 预览渲染队列繁忙（最多 2 路并发），请稍后重试"
        )
    try:
        filled_docx = render_docx_bytes(source_bytes, context)
        pdf_bytes, page_count, page_size = convert_docx_to_pdf(
            filled_docx,
            converter=converter,
            timeout_seconds=timeout_seconds,
        )
    finally:
        _release_preview_slot(slot_key)

    if cache_key:
        cache.set(
            cache_key,
            {
                "pdf_bytes": pdf_bytes,
                "page_count": page_count,
                "page_width": page_size[0],
                "page_height": page_size[1],
            },
            timeout=PREVIEW_CACHE_TTL_SECONDS,
        )
    return pdf_bytes, page_count, page_size, False


def list_contract_variables_payload() -> dict[str, Any]:
    """Return structured variable catalog for GET /contract-templates/variables."""

    groups_order: list[tuple[str, str]] = []
    seen: set[str] = set()
    for spec in CONTRACT_VARIABLE_LIST:
        if spec.group not in seen:
            seen.add(spec.group)
            groups_order.append((spec.group, spec.group_label))

    items = [
        {
            "name": spec.name,
            "placeholder": f"{{{{{spec.name}}}}}",
            "group": spec.group,
            "group_label": spec.group_label,
            "source_type": spec.source_type,
            "resolver_key": spec.resolver_key,
            "description": spec.description,
            "format_rule": spec.format_rule,
            "mock_value": spec.mock_value,
            "default_required": spec.default_required,
            "default_empty_display": spec.default_empty_display,
        }
        for spec in CONTRACT_VARIABLE_LIST
    ]
    return {
        "groups": [{"key": k, "label": label} for k, label in groups_order],
        "items": items,
        "default_sign_anchors": DEFAULT_SIGN_ANCHORS,
        "deprecated_variables": [
            {"name": k, "message": v} for k, v in DEPRECATED_VARIABLES.items()
        ],
    }


# ---------------------------------------------------------------------------
# 闭环 D：证明模板变量字典、证明 Word 安全体检与预盖章底板合成
# ---------------------------------------------------------------------------

CERTIFICATE_EXTRA_VARIABLE_LIST: tuple[ContractVariableSpec, ...] = (
    ContractVariableSpec(
        name="性别",
        group="certificate_person",
        group_label="证明专属信息",
        source_type="system",
        resolver_key="person.gender",
        description="员工性别（男/女）",
        format_rule="按人员档案自动带出，缺失可补填",
        mock_value="男",
        default_required=False,
    ),
    ContractVariableSpec(
        name="离职日期",
        group="certificate_term",
        group_label="证明日期与期间",
        source_type="system",
        resolver_key="resignation.last_working_date",
        description="全职离职最后工作日（§5.4）",
        format_rule="YYYY年MM月DD日",
        mock_value="2026年12月20日",
    ),
    ContractVariableSpec(
        name="最后工作日",
        group="certificate_term",
        group_label="证明日期与期间",
        source_type="system",
        resolver_key="resignation.last_working_date",
        description="离职最后工作日",
        format_rule="YYYY年MM月DD日",
        mock_value="2026年12月20日",
    ),
    ContractVariableSpec(
        name="开具日期",
        group="certificate_term",
        group_label="证明日期与期间",
        source_type="computed",
        resolver_key="certificate.issue_date",
        description="证明实际用印/开具日期（默认当日）",
        format_rule="YYYY年MM月DD日",
        mock_value="2026年12月21日",
    ),
    ContractVariableSpec(
        name="学校名称",
        group="certificate_intern",
        group_label="实习与学校信息",
        source_type="application",
        resolver_key="application.school_name",
        description="实习生院校全称（避免重复“大学”后缀）",
        format_rule="必填",
        mock_value="重庆邮电大学",
    ),
    ContractVariableSpec(
        name="专业",
        group="certificate_intern",
        group_label="实习与学校信息",
        source_type="application",
        resolver_key="application.major",
        description="实习生所学专业",
        format_rule="必填",
        mock_value="计算机科学与技术",
    ),
    ContractVariableSpec(
        name="实习开始日期",
        group="certificate_intern",
        group_label="实习与学校信息",
        source_type="system",
        resolver_key="internship.start_date",
        description="实际到岗/实习合同开始日期",
        format_rule="YYYY年MM月DD日",
        mock_value="2026年07月01日",
    ),
    ContractVariableSpec(
        name="实习结束日期",
        group="certificate_intern",
        group_label="实习与学校信息",
        source_type="system",
        resolver_key="internship.end_date",
        description="实际离岗/实习合同结束日期",
        format_rule="YYYY年MM月DD日",
        mock_value="2026年12月20日",
    ),
    ContractVariableSpec(
        name="实习岗位",
        group="certificate_intern",
        group_label="实习与学校信息",
        source_type="system",
        resolver_key="assignment.position_name",
        description="实习岗位名称（禁止模板写死岗位）",
        format_rule="必填",
        mock_value="算法标注实习生",
    ),
    ContractVariableSpec(
        name="证明用途",
        group="certificate_application",
        group_label="申请与自定义字段",
        source_type="application",
        resolver_key="application.purpose",
        description="申请单填报的证明用途（如签证、落户、贷款等）",
        format_rule="选填",
        mock_value="办理个人业务",
        default_required=False,
    ),
    ContractVariableSpec(
        name="统计期间",
        group="certificate_application",
        group_label="申请与自定义字段",
        source_type="manual",
        resolver_key="manual.stat_period",
        description="薪资证明统计期间（由人事核定填写，不预设口径）",
        format_rule="人工核定",
        mock_value="2026年01月至2026年12月",
        default_required=True,
    ),
    ContractVariableSpec(
        name="实发月薪",
        group="certificate_application",
        group_label="申请与自定义字段",
        source_type="manual",
        resolver_key="manual.monthly_income",
        description="薪资证明核定金额（由人事核定，不预设为合同基本工资）",
        format_rule="金额（元/月）",
        mock_value="8500",
        default_required=True,
    ),
)

CERTIFICATE_VARIABLE_LIST: tuple[ContractVariableSpec, ...] = (
    CONTRACT_VARIABLE_LIST + CERTIFICATE_EXTRA_VARIABLE_LIST
)
CERTIFICATE_VARIABLE_REGISTRY: dict[str, ContractVariableSpec] = {
    spec.name: spec for spec in CERTIFICATE_VARIABLE_LIST
}

_HARDCODED_ID_RE = re.compile(
    r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)"
)
_HARDCODED_MOBILE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_DUP_SUFFIX_RE = re.compile(
    r"(?:部部|大学大学|有限公司有限公司|\{\{[^}]*学校[^}]*\}\}\s*大学|\{\{[^}]*部门[^}]*\}\}\s*部)"
)
_FIXED_CO_RE = re.compile(
    r"[\u4e00-\u9fff]{2,24}(?:人工智能|数据|科技|信息|网络)?(?:有限(?:责任)?公司)"
)
MAX_BASEPLATE_PIXELS = 40_000_000


def _build_certificate_suggested_mappings(
    declared_variables: list[str],
    existing_mappings: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    by_var: dict[str, dict[str, Any]] = {}
    for item in existing_mappings or []:
        if isinstance(item, dict) and isinstance(item.get("var"), str):
            by_var[item["var"].strip()] = dict(item)

    result: list[dict[str, Any]] = []
    for var_name in declared_variables:
        existing = by_var.get(var_name)
        spec = CERTIFICATE_VARIABLE_REGISTRY.get(var_name)
        if spec is not None:
            result.append(
                {
                    "var": var_name,
                    "source": str((existing or {}).get("source") or spec.source_type),
                    "resolver_key": str((existing or {}).get("resolver_key") or spec.resolver_key),
                    "required": bool(
                        existing.get("required")
                        if existing is not None and "required" in existing
                        else spec.default_required
                    ),
                    "default_value": str((existing or {}).get("default_value") or ""),
                    "empty_display": str(
                        (existing or {}).get("empty_display")
                        if existing is not None and "empty_display" in existing
                        else spec.default_empty_display
                    ),
                    "format": str((existing or {}).get("format") or spec.format_rule),
                    "confirmed": True,
                }
            )
        else:
            # 非注册表自定义变量：未显式确认时标 confirmed=False，防草稿直发导致错别字逃逸
            is_confirmed = bool(
                existing is not None
                and str(existing.get("source") or "").strip().lower() == "manual"
                and existing.get("confirmed", True) is True
            )
            result.append(
                {
                    "var": var_name,
                    "source": "manual",
                    "resolver_key": "",
                    "required": bool(existing.get("required", True)) if existing else True,
                    "default_value": str((existing or {}).get("default_value") or ""),
                    "empty_display": str((existing or {}).get("empty_display") or ""),
                    "format": str((existing or {}).get("format") or "文本"),
                    "confirmed": is_confirmed,
                }
            )
    return result


def inspect_certificate_docx(
    raw_bytes: bytes,
    file_name: str,
    *,
    expected_company_name: str = "",
    other_company_names: list[str] | tuple[str, ...] | None = None,
    field_mappings: list[dict[str, Any]] | None = None,
    strict_unmapped: bool = False,
) -> TemplateInspectionResult:
    """证明 Word 模板体检：复用沙箱与防炸弹（不校验双签 4 锚点），扫描写死证件号与错误落款公司。"""

    file_sha256 = validate_docx_archive(raw_bytes, file_name)
    errors: list[str] = []
    warnings: list[str] = []

    mapped_sources: dict[str, str] = {}
    confirmed_custom: set[str] = set()
    invalid_custom_sources: list[str] = []
    for item in field_mappings or []:
        if isinstance(item, dict) and isinstance(item.get("var"), str):
            var_k = item["var"].strip()
            src_v = str(item.get("source") or "").strip().lower()
            if not var_k:
                continue
            if var_k not in CERTIFICATE_VARIABLE_REGISTRY:
                if src_v and src_v != "manual":
                    invalid_custom_sources.append(f"{{{{{var_k}}}}}({src_v})")
                elif src_v == "manual" and item.get("confirmed", True) is True:
                    mapped_sources[var_k] = "manual"
                    confirmed_custom.add(var_k)
            elif src_v in {"system", "computed", "manual", "application"}:
                mapped_sources[var_k] = src_v

    if invalid_custom_sources:
        errors.append(
            f"非白名单自定义占位符无系统解析器，仅允许设为发送前人工填写："
            f"{'、'.join(invalid_custom_sources[:5])}"
        )

    xml_entries = _extract_xml_texts(raw_bytes)
    stripped_xml_all = "\n".join(_strip_xml_tags(entry) for entry in xml_entries)
    try:
        plain_text = _extract_docx_all_text(raw_bytes)
    except Exception as exc:
        raise ContractRenderError("CORRUPTED_DOCX", "无法解析 Word 文档正文内容") from exc

    scan_surfaces = [stripped_xml_all, plain_text]
    for surface in scan_surfaces:
        if _JINJA_TAG_RE.search(surface):
            errors.append("检测到禁止使用的模板控制流标签（{% ... %}），证明模板仅允许纯变量占位符")
            break

    bad_expressions: list[str] = []
    extracted_from_text: set[str] = set()
    for surface in scan_surfaces:
        for match in _JINJA_EXPR_RE.finditer(surface):
            raw_expr = match.group(1).strip()
            if not raw_expr:
                bad_expressions.append("{{}}")
                continue
            if _DANGEROUS_EXPR_TOKENS_RE.search(raw_expr) or not _VALID_VAR_NAME_RE.match(raw_expr):
                if raw_expr not in bad_expressions:
                    bad_expressions.append(raw_expr)
            else:
                extracted_from_text.add(raw_expr)

    if bad_expressions:
        sample = "、".join(f"{{{{{expr}}}}}" for expr in bad_expressions[:5])
        errors.append(f"检测到非法模板表达式（禁止属性访问、双下划线、函数调用或运算符）：{sample}")

    sandbox_env = ImmutableSandboxedEnvironment()
    docxtpl_vars: set[str] = set()
    try:
        tpl = DocxTemplate(io.BytesIO(raw_bytes))
        raw_vars = tpl.get_undeclared_template_variables(jinja_env=sandbox_env)
        for v in raw_vars:
            docxtpl_vars.add(str(v).strip())
    except jinja_exceptions.TemplateSyntaxError:
        errors.append("Word 模板占位符存在语法错误，请检查 {{变量名}} 成对闭合且无非法控制语句")
    except Exception as exc:
        raise ContractRenderError("DOCX_PARSE_FAILED", "解析 Word 模板占位符失败") from exc

    all_vars = sorted(v for v in (docxtpl_vars | extracted_from_text) if v)

    for var_name in all_vars:
        if not _VALID_VAR_NAME_RE.match(var_name):
            errors.append(f"占位符 {{{{{var_name}}}}} 命名不合法，仅允许中文、字母、数字与下划线")
            continue
        if (
            strict_unmapped
            and var_name not in CERTIFICATE_VARIABLE_REGISTRY
            and var_name not in confirmed_custom
        ):
            errors.append(
                f"自定义占位符 {{{{{var_name}}}}} 尚未确认字段映射，"
                "请在第 2 步确认来源为人工填写后再发布"
            )

    # 扫描疑似写死的身份证号、手机号、重复后缀与错误固定落款公司（含 XML 文本框，§5.4）
    combined_scan = f"{plain_text}\n{stripped_xml_all}"
    if _HARDCODED_ID_RE.search(combined_scan):
        warnings.append("检测到正文疑似残留固定 18 位身份证号，请核对并替换为 {{身份证号}}")
    if _HARDCODED_MOBILE_RE.search(combined_scan):
        warnings.append("检测到正文疑似残留固定 11 位手机号，请核对并替换为 {{手机号}}")
    if _DUP_SUFFIX_RE.search(combined_scan):
        warnings.append(
            "检测到疑似重复后缀（如“部部”、“大学大学”或占位符紧邻重复后缀），请核对衔接文案"
        )
    clean_expected_co = (expected_company_name or "").strip()
    if clean_expected_co:
        found_cos = {m.group(0).strip() for m in _FIXED_CO_RE.finditer(combined_scan)}
        for other_co in other_company_names or []:
            other_clean = str(other_co or "").strip()
            if (
                other_clean
                and other_clean != clean_expected_co
                and other_clean not in clean_expected_co
                and clean_expected_co not in other_clean
                and other_clean in combined_scan
            ):
                found_cos.add(other_clean)
        mismatched = sorted(
            co
            for co in found_cos
            if co != clean_expected_co
            and co not in clean_expected_co
            and clean_expected_co not in co
        )
        if mismatched:
            errors.append(
                f"证明模板正文存在与当前签发公司「{clean_expected_co}」不符的固定落款公司："
                f"{'、'.join(mismatched[:3])}，请替换为 {{{{公司名称}}}} 或修正落款"
            )

    suggested = _build_certificate_suggested_mappings(all_vars, field_mappings)
    return TemplateInspectionResult(
        ok=len(errors) == 0,
        file_sha256=file_sha256,
        declared_variables=all_vars,
        detected_anchors={},
        errors=errors,
        warnings=warnings,
        suggested_field_mappings=suggested,
    )


def build_certificate_mock_context(
    *,
    company_name: str = "",
    declared_variables: list[str] | None = None,
    field_mappings: list[dict[str, Any]] | None = None,
    overrides: dict[str, Any] | None = None,
) -> dict[str, str]:
    context: dict[str, str] = {spec.name: spec.mock_value for spec in CERTIFICATE_VARIABLE_LIST}
    if company_name:
        context["公司名称"] = company_name
    for mapping in field_mappings or []:
        if not isinstance(mapping, dict):
            continue
        var_name = str(mapping.get("var", "")).strip()
        if not var_name:
            continue
        default_val = str(mapping.get("default_value") or "").strip()
        if var_name not in context or default_val:
            context[var_name] = default_val or context.get(var_name) or f"[示例-{var_name}]"
    for var_name in declared_variables or []:
        if var_name not in context:
            context[var_name] = f"[示例-{var_name}]"
    for key, val in (overrides or {}).items():
        if isinstance(key, str) and key.strip() and val is not None:
            context[key.strip()] = str(val)
    return context


def list_certificate_variables_payload() -> dict[str, Any]:
    groups_order: list[tuple[str, str]] = []
    seen: set[str] = set()
    for spec in CERTIFICATE_VARIABLE_LIST:
        if spec.group not in seen:
            seen.add(spec.group)
            groups_order.append((spec.group, spec.group_label))

    items = [
        {
            "name": spec.name,
            "placeholder": f"{{{{{spec.name}}}}}",
            "group": spec.group,
            "group_label": spec.group_label,
            "source_type": spec.source_type,
            "resolver_key": spec.resolver_key,
            "description": spec.description,
            "format_rule": spec.format_rule,
            "mock_value": spec.mock_value,
            "default_required": spec.default_required,
            "default_empty_display": spec.default_empty_display,
        }
        for spec in CERTIFICATE_VARIABLE_LIST
    ]
    return {
        "groups": [{"key": k, "label": label} for k, label in groups_order],
        "items": items,
    }


def _png_bytes_to_pdf_bytes(png_bytes: bytes) -> bytes:
    from PIL import Image

    try:
        with Image.open(io.BytesIO(png_bytes)) as img:
            if img.width <= 0 or img.height <= 0:
                raise ContractRenderError("BASEPLATE_PNG_INVALID", "PNG 预盖章底板尺寸非法")
            if img.width * img.height > MAX_BASEPLATE_PIXELS:
                raise ContractRenderError(
                    "BASEPLATE_PNG_TOO_LARGE",
                    "PNG 预盖章底板像素过大（上限 4000 万像素），请压缩后再上传",
                )
            # 透明通道铺纯白底再转 RGB，杜绝 RGBA/LA/P 透明 PNG 变黑底
            if img.mode in {"RGBA", "LA"} or (img.mode == "P" and "transparency" in img.info):
                rgba = img.convert("RGBA")
                white_bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                rgb = Image.alpha_composite(white_bg, rgba).convert("RGB")
            else:
                rgb = img.convert("RGB")
            buf = io.BytesIO()
            rgb.save(buf, format="PDF", resolution=72.0)
            return buf.getvalue()
    except ContractRenderError:
        raise
    except Exception as exc:
        raise ContractRenderError(
            "BASEPLATE_PNG_INVALID", "PNG 预盖章底板无法转换为 PDF 背景"
        ) from exc


def compose_certificate_pdf_with_baseplate(
    content_pdf_bytes: bytes,
    baseplate_bytes: bytes,
    baseplate_type: str,
) -> tuple[bytes, int]:
    """将正文 PDF 叠加合成到已核准预盖章公司底板上（按正文实际页宽页高精确缩放对齐）。"""
    from pypdf import PdfWriter

    if not content_pdf_bytes or not content_pdf_bytes.startswith(b"%PDF"):
        raise ContractRenderError("INVALID_CONTENT_PDF", "证明正文 PDF 无效，无法合成底板")
    clean_type = str(baseplate_type or "pdf").strip().lower()
    if clean_type == "png":
        bp_pdf_bytes = _png_bytes_to_pdf_bytes(baseplate_bytes)
    elif clean_type == "pdf":
        if not baseplate_bytes or not baseplate_bytes.startswith(b"%PDF"):
            raise ContractRenderError("BASEPLATE_PDF_INVALID", "PDF 预盖章底板文件无效")
        bp_pdf_bytes = baseplate_bytes
    else:
        raise ContractRenderError("BASEPLATE_TYPE_UNSUPPORTED", f"不支持的底板格式：{clean_type}")

    try:
        content_reader = PdfReader(io.BytesIO(content_pdf_bytes))
        if len(content_reader.pages) < 1:
            raise ContractRenderError("EMPTY_CONTENT_PDF", "证明正文 PDF 页数为 0")
        writer = PdfWriter()
        for content_page in content_reader.pages:
            # 每页重新读取底板避免 pypdf 页面对象共享变异
            bp_reader = PdfReader(io.BytesIO(bp_pdf_bytes))
            if len(bp_reader.pages) < 1:
                raise ContractRenderError("BASEPLATE_EMPTY", "预盖章底板页数为 0")
            attached_page = writer.add_page(bp_reader.pages[0])
            target_w = float(content_page.mediabox.width)
            target_h = float(content_page.mediabox.height)
            if target_w > 0 and target_h > 0:
                attached_page.scale_to(target_w, target_h)
            attached_page.merge_page(content_page)
        out = io.BytesIO()
        writer.write(out)
        merged = out.getvalue()
        return merged, len(content_reader.pages)
    except ContractRenderError:
        raise
    except Exception as exc:
        raise ContractRenderError("BASEPLATE_COMPOSE_FAILED", "证明与预盖章底板合成失败") from exc
