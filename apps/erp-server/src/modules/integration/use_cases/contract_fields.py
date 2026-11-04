"""Pure contract allowlist; source IDs must be explicitly configured by the caller.

All results are JSON-safe defensive projections. This module never fetches links,
recalculates formulas, logs payloads, or accesses Django/database state. The preset
is metadata evidence, not an enabled source configuration.
"""

import re
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, DecimalException
from types import MappingProxyType
from urllib.parse import urlsplit

CONTRACT_FIELDS = (
    "合同编号",
    "申请编号",
    "合同名称",
    "合同类型",
    "合同扫描件",
    "双签合同附件",
    "合同附件（超链接）",
    "申请事由",
    "工位数",
    "合同状态",
    "签订日期",
    "合同开始日期",
    "合同到期日期",
    "甲方名称",
    "乙方名称",
    "甲方银行账户信息",
    "乙方银行账户信息（含账号、开户行、名称）",
    "单价",
    "数量（面积/台数等）",
    "合同总金额",
    "标的物（项目/用途/地点）",
    "合同主要条款（付款周期/单价/计价方式/付款周期及方式等）",
    "负责人",
    "创建人",
    "创建时间",
    "最后更新时间",
    "合同期",
    "AI提取结果",
    "合同扫描件附件",
    "人工已复核",
    "智能文档处理错误",
    "智能文档处理文件ID",
    "智能文档处理状态",
    "合同月数",
    "月均费用",
    "预算科目",
    "本月费用",
    "采购发生月份",
    "采购发生金额",
    "是否物资采购",
)

EXCLUDED_MONTHLY_FIELDS = tuple(
    f"{year}-{month:02d}费用"
    for year in range(2026, 2032)
    for month in range(8 if year == 2026 else 1, 13)
)

# Verified user-visible schema on 2026-11-03; the five absent fields have no IDs.
# The sole name alias is explicit: source 合同附件 -> 合同附件（超链接）.
KNOWN_SOURCE_MAPPING = MappingProxyType(
    {
        "合同编号": "fldX0H7gcH",
        "申请编号": "fldQ8bpfbZ",
        "合同名称": "fldTjNg5iR",
        "合同类型": "fld5wOI2jY",
        "合同扫描件": "fldKk7Gyzh",
        "双签合同附件": "fld3OUFgB1",
        "合同附件（超链接）": "fldYKjupUK",
        "申请事由": "fldG9WmntF",
        "工位数": "fldp0wbP8R",
        "合同状态": "fldIQODnMZ",
        "签订日期": "fldswRRXfT",
        "合同开始日期": "fldzFlrQh4",
        "合同到期日期": "fldYjIuRUu",
        "甲方名称": "fldALHnGPd",
        "乙方名称": "fldBBYXdAM",
        "甲方银行账户信息": "fldJvYkYTm",
        "乙方银行账户信息（含账号、开户行、名称）": "fldBd86pmg",
        "单价": "fldzvLUvXv",
        "数量（面积/台数等）": "fldzZJ4XhZ",
        "合同总金额": "fldKe9nEEg",
        "标的物（项目/用途/地点）": "fldx8hJSSV",
        "合同主要条款（付款周期/单价/计价方式/付款周期及方式等）": "fldLOJBirA",
        "负责人": "fldicANKI3",
        "创建人": "fldWcqKhek",
        "创建时间": "fldseZMz6i",
        "最后更新时间": "fldkun9j2r",
        "合同期": "fldQM3H5S6",
        "AI提取结果": "fld0HsA3tK",
        "人工已复核": "fldWFJyXal",
        "智能文档处理错误": "fldoAoLUe8",
        "智能文档处理文件ID": "fld4VQr2Y3",
        "智能文档处理状态": "fldOeGB6xq",
        "采购发生月份": "fldK5wNGdY",
        "采购发生金额": "fldqKpdsQ1",
        "是否物资采购": "fldFgnQv0Q",
    }
)

_KINDS = {
    **dict.fromkeys(CONTRACT_FIELDS, "text"),
    **dict.fromkeys(("申请编号", "合同附件（超链接）"), "url"),
    **dict.fromkeys(("合同扫描件", "合同扫描件附件"), "attachments"),
    "双签合同附件": "lookup_urls",
    **dict.fromkeys(
        ("签订日期", "合同开始日期", "合同到期日期", "创建时间", "最后更新时间", "采购发生月份"),
        "date",
    ),
    **dict.fromkeys(("合同总金额", "采购发生金额"), "number"),
    **dict.fromkeys(("负责人", "创建人"), "users"),
    "人工已复核": "boolean",
    **dict.fromkeys(("合同月数", "月均费用", "预算科目", "本月费用", "是否物资采购"), "formula"),
}
CONTRACT_FIELD_TYPES = MappingProxyType(_KINDS)

MAX_TEXT_LENGTH = 100_000
MAX_ITEMS = 100
_ID = re.compile(r"[A-Za-z0-9_-]{1,256}\Z", re.ASCII)
_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
_DATE = re.compile(r"[0-9]{4}[-/][0-9]{2}[-/][0-9]{2}\Z")
_DATETIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})\Z"
)


class ContractFieldError(ValueError):
    """A sanitized row/configuration error; field is canonical, never a raw value."""

    def __init__(self, code: str, *, field: str | None = None):
        super().__init__(code)
        self.code = code
        self.field = field


class _InvalidValue(Exception):
    pass


def _require(valid):
    if not valid:
        raise _InvalidValue


def validate_contract_mapping(mapping: Mapping[str, str]) -> dict[str, str]:
    """Return a detached canonical->source-ID map, rejecting ambiguous mappings."""
    valid = isinstance(mapping, Mapping) and len(mapping) <= len(CONTRACT_FIELDS)
    if valid:
        valid = all(
            isinstance(name, str)
            and name in CONTRACT_FIELD_TYPES
            and isinstance(source_id, str)
            and _ID.fullmatch(source_id) is not None
            for name, source_id in mapping.items()
        )
    if not valid:
        raise ContractFieldError("contract_mapping_invalid")
    if len(set(mapping.values())) != len(mapping):
        raise ContractFieldError("contract_mapping_invalid")
    return dict(mapping)


def field_status(mapping: Mapping[str, str]) -> dict[str, dict]:
    """Describe all 40 source slots independently of record-level absence/null."""
    configured = validate_contract_mapping(mapping)
    return {
        name: {
            "status": "mapped" if name in configured else "source_unavailable",
            "source_field_id": configured.get(name),
        }
        for name in CONTRACT_FIELDS
    }


def _text(value, *, limit=MAX_TEXT_LENGTH):
    _require(isinstance(value, str) and len(value) <= limit)
    _require("\x00" not in value)
    # JSON can decode lone UTF-16 surrogates; those are not Unicode scalars and
    # cannot be persisted as UTF-8. Supplementary scalars (e.g. emoji) stay valid.
    _require(not any(0xD800 <= ord(char) <= 0xDFFF for char in value))
    return value


def _number(value):
    _require(type(value) in (str, int, float, Decimal))
    # Bound text before parsing; bound exponents before any fixed-point expansion.
    text = str(value)
    _require(len(text) <= 128 and _DECIMAL.fullmatch(text) is not None)
    number = Decimal(text)
    _require(number.is_finite())
    _require(len(number.as_tuple().digits) <= 38 and -12 <= number.as_tuple().exponent <= 24)
    _require(number.copy_abs() < Decimal("1e24"))
    return format(number, "f")


def _date(value):
    """Accept date/aware ISO strings or integer Unix milliseconds; never guess seconds."""
    if type(value) is int:
        _require(-62_135_596_800_000 <= value <= 253_402_300_799_999)
        parsed = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=value)
    else:
        text = _text(value, limit=64)
        if _DATE.fullmatch(text):
            _require(text[4] == text[7])
            return date.fromisoformat(text.replace("/", "-")).isoformat()
        _require(_DATETIME.fullmatch(text) is not None)
        parsed = datetime.fromisoformat(text).astimezone(UTC)
    return parsed.isoformat().replace("+00:00", "Z")


def _safe_url(value):
    text = _text(value, limit=4096)
    _require(bool(text) and not any(char.isspace() or ord(char) < 32 for char in text))
    _require("\\" not in text and "\x7f" not in text)
    parsed = urlsplit(text)
    _require(parsed.scheme in ("http", "https") and bool(parsed.hostname))
    _require(parsed.username is None and parsed.password is None)
    _require(parsed.port is None or 1 <= parsed.port <= 65535)
    return text


def _url(value):
    """A URL string or normalized {url, text?}; unknown properties are discarded."""
    if isinstance(value, str):
        return "" if value == "" else _safe_url(value)
    _require(type(value) is dict and "url" in value)
    result = {"url": _safe_url(value["url"])}
    if "text" in value:
        result["text"] = _text(value["text"])
    return result


def _items(value, *, limit=MAX_ITEMS):
    _require(type(value) is list and len(value) <= limit)
    return value


def _attachments(value):
    result = []
    for item in _items(value):
        _require(type(item) is dict)
        _require(not ("token" in item and "file_token" in item))
        token = _text(item.get("token", item.get("file_token")), limit=256)
        _require(_ID.fullmatch(token) is not None)
        projected = {"token": token}
        if "name" in item:
            projected["name"] = _text(item["name"], limit=1024)
        _require(not ("mime" in item and "type" in item))
        if "mime" in item or "type" in item:
            projected["mime"] = _text(item.get("mime", item.get("type")), limit=256)
        if "size" in item:
            _require(type(item["size"]) is int and 0 <= item["size"] <= 2**63 - 1)
            projected["size"] = item["size"]
        if "url" in item:
            projected["url"] = _safe_url(item["url"])
        result.append(projected)
    return result


def _users(value):
    items = [value] if type(value) is dict else _items(value, limit=1)
    result = []
    for item in items:
        _require(type(item) is dict)
        identifier = _text(item.get("id"), limit=256)
        _require(_ID.fullmatch(identifier) is not None)
        projected = {"id": identifier}
        if "name" in item:
            projected["name"] = _text(item["name"], limit=1024)
        result.append(projected)
    return result


def _formula_scalar(value):
    if value is None or type(value) is bool:
        return value
    if isinstance(value, str):
        return _text(value)
    return _number(value)


def _normalize(kind, value):
    if value is None:
        return None
    if kind == "boolean":
        _require(type(value) is bool)
        return value
    if kind == "formula":
        if type(value) is list:
            return [_formula_scalar(item) for item in _items(value)]
        return _formula_scalar(value)
    if kind == "lookup_urls":
        # Explicit normalized boundary only; live Feishu wrappers remain unverified.
        return [_url(item) for item in _items(value)]
    return {
        "text": _text,
        "url": _url,
        "number": _number,
        "date": _date,
        "attachments": _attachments,
        "users": _users,
    }[kind](value)


def filter_contract_fields(raw: dict, mapping: Mapping[str, str]) -> dict:
    """Filter by configured IDs before processing; reject an entire malformed row.

    Missing source IDs are omitted, explicit null stays None, numeric values become
    exact decimal strings. The caller must retain its previous successful row on
    ContractFieldError. Never persist/log the unfiltered input or exception locals.
    """
    configured = validate_contract_mapping(mapping)
    if type(raw) is not dict:
        raise ContractFieldError("contract_row_invalid")
    result = {}
    for name, source_id in configured.items():
        if source_id not in raw:
            continue
        invalid = False
        try:
            normalized = _normalize(CONTRACT_FIELD_TYPES[name], raw[source_id])
        except (_InvalidValue, ValueError, TypeError, OverflowError, DecimalException):
            invalid = True
        # Raise outside the except block so built-in parser errors/raw data are not
        # retained as exception context or exposed by ordinary exception logging.
        if invalid:
            raise ContractFieldError("contract_value_invalid", field=name)
        result[name] = normalized
    return result
