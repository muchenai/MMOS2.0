"""Exact approved template, with source coordinates and independent identity evidence."""

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from io import BytesIO
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.cell.read_only import EMPTY_CELL
from openpyxl.utils.exceptions import InvalidFileException

SHEET = "打款明细（请在此表填写）"
HEADERS = ("自由职业者姓名(必填)", "身份证号(必填)", "明细金额(单位:元)(必填)", "备注")


@dataclass(frozen=True)
class ParsedLine:
    row_number: int
    name: str
    identity_number: str = field(repr=False)
    amount: Decimal
    remark: str


@dataclass(frozen=True)
class ParseIssue:
    row_number: int | None
    column: str | None
    code: str


@dataclass(frozen=True)
class IdentityObservation:
    row_number: int
    name: str
    identity_number: str = field(repr=False)


@dataclass(frozen=True)
class ParsedSettlement:
    sheet_name: str
    lines: tuple[ParsedLine, ...]
    issues: tuple[ParseIssue, ...]
    identities: tuple[IdentityObservation, ...]
    identity_scan_complete: bool


def parse_settlement_workbook(content: bytes) -> ParsedSettlement:
    try:
        book = load_workbook(BytesIO(content), read_only=True, data_only=False)
    except (BadZipFile, InvalidFileException, OSError, ValueError, KeyError):
        return ParsedSettlement(SHEET, (), (ParseIssue(None, None, "workbook_invalid"),), (), False)
    try:
        if SHEET not in book.sheetnames:
            return ParsedSettlement(
                SHEET, (), (ParseIssue(None, None, "sheet_missing"),), (), False
            )
        sheet = book[SHEET]
        # XLSX dimensions are producer metadata, not evidence of row completeness.
        sheet.reset_dimensions()
        rows = sheet.iter_rows()
        header = next(rows, ())
        values = [cell.value for cell in header]
        if any(values.count(label) != 1 for label in HEADERS):
            return ParsedSettlement(SHEET, (), (ParseIssue(1, None, "header_invalid"),), (), False)
        columns = [values.index(label) for label in HEADERS]
        lines, issues, identities = [], [], []
        complete = True
        for number, cells in enumerate(rows, 2):
            if all(cell.value is None or cell.value == "" for cell in cells):
                continue
            selected = [cells[index] if index < len(cells) else EMPTY_CELL for index in columns]
            name, identity, amount, remark = selected
            valid_identity = (
                isinstance(name.value, str)
                and bool(name.value.strip())
                and isinstance(identity.value, str)
                and bool(identity.value.strip())
                and name.data_type != "f"
                and identity.data_type != "f"
                and len(name.value) <= 128
                and len(identity.value) <= 128
            )
            if valid_identity:
                identities.append(
                    IdentityObservation(number, name.value.strip(), identity.value.strip())
                )
            else:
                complete = False
                issues.append(ParseIssue(number, HEADERS[1], "identity_text_required"))
            try:
                if (
                    amount.data_type == "f"
                    or amount.value is None
                    or isinstance(amount.value, bool)
                ):
                    raise InvalidOperation
                money = Decimal(str(amount.value))
                if not money.is_finite() or abs(money) >= Decimal("10000000000000000"):
                    raise InvalidOperation
                if money.as_tuple().exponent < -2:
                    issues.append(ParseIssue(number, HEADERS[2], "amount_precision"))
                    continue
            except (InvalidOperation, ValueError):
                issues.append(ParseIssue(number, HEADERS[2], "amount_invalid"))
                continue
            if remark.data_type == "f":
                issues.append(ParseIssue(number, HEADERS[3], "formula_unavailable"))
                continue
            if valid_identity:
                lines.append(
                    ParsedLine(
                        number,
                        name.value.strip(),
                        identity.value.strip(),
                        money,
                        str(remark.value or ""),
                    )
                )
        return ParsedSettlement(SHEET, tuple(lines), tuple(issues), tuple(identities), complete)
    finally:
        book.close()
