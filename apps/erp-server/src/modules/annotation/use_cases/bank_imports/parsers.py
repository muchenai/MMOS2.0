"""Bounded, side-effect-free bank adapters. Source cells never enter logs."""

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook

MAX_UPLOAD = 10 * 1024 * 1024
MAX_EXPANDED = 100 * 1024 * 1024
MAX_ROWS = 30000
MAX_COLUMNS = 100
CNY = {"CNY", "RMB", "人民币", "人民币元", "156"}
CURRENCY_COLUMNS = {"币种", "交易货币", "交易币种"}


class StatementError(ValueError):
    """User-safe validation error without source data."""


@dataclass
class StatementRow:
    row_number: int
    raw: list
    transaction_at: datetime | None = None
    has_time: bool | None = None
    income: Decimal = Decimal("0.00")
    expense: Decimal = Decimal("0.00")
    bank_balance: Decimal | None = None
    counterparty_name: str = ""
    counterparty_account: str = ""
    summary: str = ""
    bank_reference: str = ""
    reliable_reference: str = ""
    fingerprint: str = ""
    error: str = ""

    @property
    def valid(self):
        return not self.error


@dataclass
class Statement:
    format: str
    rows: list[StatementRow]
    warnings: list[str] = field(default_factory=list)


def _text(value):
    return "" if value is None else str(value).strip()


def _header(value):
    label = re.split(r"[\[【]", _text(value), maxsplit=1)[0]
    return re.sub(r"[\s\n\r_（）()/：:.-]", "", label).lower()


def _columns(headers, *aliases):
    normalized_aliases = {_header(alias) for alias in aliases}
    return [index for index, header in enumerate(headers) if header in normalized_aliases]


def _column(headers, *aliases):
    for alias in aliases:
        normalized = _header(alias)
        for index, header in enumerate(headers):
            if header == normalized:
                return index
    raise StatementError("银行模板缺少必要列")


def _has(headers, *aliases):
    try:
        _column(headers, *aliases)
    except StatementError:
        return False
    return True


def _identify(headers):
    if (
        _has(headers, "凭证号")
        and _has(headers, "对方账号")
        and _has(headers, "转入", "转入金额")
        and _has(headers, "转出", "转出金额")
    ):
        return "ICBC"
    if all(_has(headers, name) for name in ["交易流水号", "交易账号", "收入金额", "支出金额"]):
        return "RURAL"
    if all(_has(headers, name) for name in ["付款人账号", "收款人账号", "交易类型"]):
        return "BOC"
    if (
        _has(headers, "账号")
        and _has(headers, "借方", "借方金额")
        and _has(headers, "贷方", "贷方金额")
        and _has(headers, "流水号")
    ):
        return "CMB"
    return ""


def _money(value, *, empty=True):
    if value is None or _text(value) in {"", "-", "--"}:
        if empty:
            return Decimal("0.00")
        return None
    try:
        text = _text(value).replace("，", ",")
        if isinstance(value, str) and not re.fullmatch(
            r"[+-]?(?:(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d*)?|\.\d+)", text
        ):
            raise InvalidOperation
        result = Decimal(text.replace(",", ""))
        if not result.is_finite() or abs(result) >= Decimal("10000000000000000"):
            raise InvalidOperation
        if result != result.quantize(Decimal("0.01")):
            raise InvalidOperation
        return result.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError) as exc:
        raise StatementError("金额格式或精度错误") from exc


def _account(value):
    # Numeric Excel cells have already lost leading zeros or >15 digit precision.
    if isinstance(value, (int, float, Decimal, bool)):
        raise StatementError("账号必须使用文本格式")
    return re.sub(r"\s+", "", _text(value))


def _date_time(day, clock=None):
    has_time = isinstance(day, datetime) and day.time() != time.min
    if isinstance(day, datetime):
        result = day.replace(tzinfo=None)
    elif isinstance(day, date):
        result = datetime.combine(day, time())
    else:
        text = _text(day)
        result = None
        for pattern in (
            "%Y%m%d",
            "%Y-%m-%d",
            "%Y/%m/%d",
            "%Y.%m.%d",
            "%Y-%m-%d %H:%M:%S",
            "%Y/%m/%d %H:%M:%S",
            "%Y%m%d%H%M%S",
            "%Y-%m-%d %H:%M",
        ):
            try:
                result = datetime.strptime(text, pattern)
                has_time = "%H" in pattern
                break
            except ValueError:
                pass
        if result is None:
            raise StatementError("交易日期格式错误")
    if clock is not None and _text(clock):
        if isinstance(clock, datetime):
            parsed = clock.time()
        elif isinstance(clock, time):
            parsed = clock
        else:
            text = _text(clock)
            if re.fullmatch(r"\d{1,6}", text):
                text = text.zfill(6)
            parsed = None
            for pattern in ("%H%M%S", "%H:%M:%S", "%H:%M"):
                try:
                    parsed = datetime.strptime(text, pattern).time()
                    break
                except ValueError:
                    pass
            if parsed is None:
                raise StatementError("交易时间格式错误")
        result = datetime.combine(result.date(), parsed)
        has_time = True
    return result, has_time


def _json_cell(value):
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    return value


def _parse_row(kind, headers, values, number, account_number):
    row = StatementRow(number, [_json_cell(value) for value in values])

    def get(*names, required=True):
        try:
            index = _column(headers, *names)
            return values[index] if index < len(values) else None
        except StatementError:
            if required:
                raise
            return None

    def get_unique(*names, parse, label, required=True, default=None):
        indices = _columns(headers, *names)
        if not indices:
            if required:
                raise StatementError("银行模板缺少必要列")
            return default
        found = []
        for idx in indices:
            raw_cell = values[idx] if idx < len(values) else None
            if raw_cell is None or _text(raw_cell) in {"", "-", "--"}:
                continue
            parsed_val = parse(raw_cell)
            if parsed_val is not None and parsed_val != "":
                found.append((idx + 1, parsed_val))
        if not found:
            return default
        distinct = {val for _, val in found}
        if len(distinct) > 1:
            cols = "、".join(f"第{col}列" for col, _ in found)
            raise StatementError(f"第{number}行{label}多列数值冲突（{cols}），请核对后重新导入")
        return found[0][1]

    try:
        # Some exports repeat currency under different or identical headers.
        currencies = {
            _text(value).upper()
            for header, value in zip(headers, values, strict=False)
            if header in CURRENCY_COLUMNS and _text(value)
        }
        if (not currencies and kind != "ICBC") or not currencies.issubset(CNY):
            raise StatementError("仅支持人民币币种")
        if kind == "ICBC":
            # Some exports omit our account entirely: the selected account is
            # authoritative then. Explicit own-account columns must agree and match.
            own = get_unique(
                "本方账号",
                "本方账户",
                "查询账号",
                "查询账户",
                "账号",
                parse=_account,
                label="本方账号",
                required=False,
                default="",
            )
            if own and own != account_number:
                raise StatementError("文件本方账户与所选账户不一致")
            row.transaction_at, row.has_time = _date_time(get("交易时间"))
            row.income = get_unique(
                "转入",
                "转入金额",
                parse=_money,
                label="转入金额",
                required=True,
                default=Decimal("0.00"),
            )
            row.expense = get_unique(
                "转出",
                "转出金额",
                parse=_money,
                label="转出金额",
                required=True,
                default=Decimal("0.00"),
            )
            row.bank_balance = get_unique(
                "余额",
                parse=lambda cell: _money(cell, empty=False),
                label="余额",
                required=True,
                default=None,
            )
            row.counterparty_name = _text(get("对方单位"))
            row.counterparty_account = _account(get("对方账号"))
            row.bank_reference = _text(get("凭证号"))
            row.summary = " / ".join(
                filter(
                    None, (_text(get(name, required=False)) for name in ["用途", "摘要", "附言"])
                )
            )
        else:
            if kind == "RURAL":
                own = get_unique("交易账号", parse=_account, label="交易账号", default="")
                row.transaction_at, row.has_time = _date_time(get("交易日期"))
                row.income = get_unique(
                    "收入金额", parse=_money, label="收入金额", default=Decimal("0.00")
                )
                row.expense = get_unique(
                    "支出金额", parse=_money, label="支出金额", default=Decimal("0.00")
                )
                row.counterparty_name = _text(get("对方账户名"))
                row.counterparty_account = _account(get("对方账号"))
                row.bank_reference = _text(get("交易流水号"))
                row.reliable_reference = row.bank_reference
                row.summary = " / ".join(
                    filter(
                        None,
                        (_text(get(name, required=False)) for name in ["用途", "备注", "摘要"]),
                    )
                )
            elif kind == "BOC":
                payer = get_unique("付款人账号", parse=_account, label="付款人账号", default="")
                payee = get_unique("收款人账号", parse=_account, label="收款人账号", default="")
                direction = _text(get("交易类型"))
                incoming = direction.startswith("来账")
                outgoing = direction.startswith("往账")
                if not (incoming or outgoing):
                    raise StatementError("交易方向不明确")
                own = payee if incoming else payer
                if own != account_number:
                    # Do not reinterpret incoming/outgoing from counterparties.
                    raise StatementError("交易方向与本方账户不一致")
                row.counterparty_account = payer if incoming else payee
                row.counterparty_name = _text(get("付款人名称" if incoming else "收款人名称"))
                row.transaction_at, row.has_time = _date_time(get("交易日期"), get("交易时间"))
                amount = get_unique(
                    "交易金额", "金额", parse=_money, label="交易金额", default=Decimal("0.00")
                )
                if incoming and amount < 0:
                    raise StatementError("来账金额方向不一致")
                # BOC exports outgoing amounts signed; direction and own account
                # are authoritative, while both signed/unsigned export variants exist.
                if outgoing:
                    amount = abs(amount)
                row.income, row.expense = (
                    (amount, Decimal("0.00")) if incoming else (Decimal("0.00"), amount)
                )
                row.bank_reference = _text(get("交易流水号", required=False))
                row.reliable_reference = (
                    _text(get("记录标识号", required=False)) or row.bank_reference
                )
                row.summary = " / ".join(
                    filter(
                        None,
                        (_text(get(name, required=False)) for name in ["摘要", "用途", "附言"]),
                    )
                )
            else:
                own = get_unique("账号", parse=_account, label="账号", default="")
                row.transaction_at, row.has_time = _date_time(
                    get("交易日"), get("交易时间", "时间")
                )
                row.income = get_unique(
                    "贷方", "贷方金额", parse=_money, label="贷方金额", default=Decimal("0.00")
                )
                row.expense = get_unique(
                    "借方", "借方金额", parse=_money, label="借方金额", default=Decimal("0.00")
                )
                row.counterparty_name = _text(get("收付方名称"))
                row.counterparty_account = _account(get("收付方账号", "收付方帐号"))
                row.bank_reference = _text(get("流水号"))
                row.reliable_reference = row.bank_reference
                row.summary = _text(get("摘要"))
                reversal = _text(get("冲账标志", required=False))
                if reversal not in {"", "0", "否", "N", "正常"}:
                    raise StatementError("冲账记录需人工核对")
            if not own:
                raise StatementError("本方账号缺失")
            if own != account_number:
                raise StatementError("文件本方账户与所选账户不一致")
            row.bank_balance = _money(get("账户余额", "余额", "交易后余额"), empty=False)
        if row.income < 0 or row.expense < 0 or bool(row.income) == bool(row.expense):
            raise StatementError("收入与支出必须且只能一项为正数")
        if (
            len(row.summary) > 1000
            or len(row.counterparty_name) > 200
            or len(row.bank_reference) > 200
            or len(row.reliable_reference) > 200
            or len(row.counterparty_account) > 100
        ):
            raise StatementError("银行字段超出长度限制")
        fingerprint = [
            row.transaction_at.isoformat(),
            str(row.income),
            str(row.expense),
            row.counterparty_account,
            row.summary,
            str(row.bank_balance),
        ]
        row.fingerprint = hashlib.sha256(
            json.dumps(fingerprint, ensure_ascii=False).encode()
        ).hexdigest()
    except StatementError as exc:
        if str(exc) == "文件本方账户与所选账户不一致":
            raise
        row.error = str(exc)
    return row


def parse_statement(source: bytes, *, account_number: str) -> Statement:
    if not source or len(source) > MAX_UPLOAD:
        raise StatementError("xlsx 文件超过大小限制")
    try:
        with ZipFile(BytesIO(source)) as archive:
            if (
                sum(info.file_size for info in archive.infolist()) > MAX_EXPANDED
                or len(archive.infolist()) > 1000
            ):
                raise StatementError("xlsx 文件解压大小超过限制")
        book = load_workbook(BytesIO(source), read_only=True, data_only=False)
    except (BadZipFile, OSError, ValueError, KeyError) as exc:
        raise StatementError("无法读取 xlsx 文件") from exc
    try:
        if len(book.worksheets) > 10:
            raise StatementError("工作表数量超过限制")
        found = []
        for sheet in book.worksheets:
            if sheet.max_column > MAX_COLUMNS or sheet.max_row > MAX_ROWS + 40:
                raise StatementError("银行文件行列数量超过限制")
            for number, cells in enumerate(
                sheet.iter_rows(max_row=min(sheet.max_row, 40), values_only=True), 1
            ):
                headers = [_header(value) for value in cells]
                kind = _identify(headers)
                if kind:
                    found.append((sheet, number, headers, kind))
                    break
        if len(found) != 1:
            raise StatementError("无法唯一识别银行模板")
        sheet, header_row, headers, kind = found[0]
        warnings = []
        for values in (
            sheet.iter_rows(max_row=header_row - 1, values_only=True) if header_row > 1 else []
        ):
            for index, value in enumerate(values):
                text = _text(value)
                label = _header(value)
                following = next(
                    (cell for cell in values[index + 1 :] if cell is not None and _text(cell)), None
                )
                currency = re.match(r"^(?:币种|交易货币|交易币种)\s*[:：]\s*(\S+)", text)
                if currency and currency[1].upper() not in CNY:
                    raise StatementError("仅支持人民币币种")
                if (
                    label in CURRENCY_COLUMNS
                    and following is not None
                    and _text(following).upper() not in CNY
                ):
                    raise StatementError("仅支持人民币币种")
                if (
                    label in {"查询账号", "查询账户", "本方账号", "本方账户"}
                    and following is not None
                    and _account(following) != account_number
                ):
                    raise StatementError("文件本方账户与所选账户不一致")
                if (
                    label in {"交易笔数", "总笔数", "记录总数", "记录条数"}
                    and following is not None
                ) and re.fullmatch(r"\d+", _text(following)):
                    warnings.append(f"声明笔数:{int(following)}")
                if re.match(r"^(查询账号|查询账户|本方账号|本方账户)\s*[:：]", text):
                    own = re.split(r"[:：]", text, maxsplit=1)[1].strip()
                    if _account(own) != account_number:
                        raise StatementError("文件本方账户与所选账户不一致")
                match = re.search(r"(?:交易笔数|总笔数|记录总数|共)\s*[:：]?\s*(\d+)", text)
                if match:
                    warnings.append(f"声明笔数:{int(match[1])}")
        rows = []
        for number, values in enumerate(
            sheet.iter_rows(min_row=header_row + 1, values_only=True), header_row + 1
        ):
            if not any(value is not None and _text(value) for value in values):
                continue
            if _text(values[0]) in {"合计", "总计", "交易合计", "本页合计"}:
                continue
            if len(rows) >= MAX_ROWS:
                raise StatementError("银行文件行数超过限制")
            rows.append(_parse_row(kind, headers, values, number, account_number))
        if not rows:
            raise StatementError("文件没有交易记录")
        counts = [int(item.split(":")[1]) for item in warnings]
        warnings = (
            ["文件声明笔数与明细数量不一致，需核对完整性"]
            if any(count != len(rows) for count in counts)
            else []
        )
        return Statement(kind, rows, warnings)
    finally:
        book.close()
