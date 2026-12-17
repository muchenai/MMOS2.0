"""§5.4：仅依财务已核准的列和锁定的按主体分摊出表，禁止生产默认样板。"""

import json
import os
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from django.conf import settings
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError
from openpyxl import Workbook

from .payslip_files import FileUnavailable, excel_number, excel_row, workbook_bytes
from .payslip_projection import NUMERIC

_COMMON = {
    "employee_no",
    "name",
    "department",
    "month",
    "entity_id",
    "entity_name",
    "tax_fee_month",
    "social_fee_month",
    "fund_fee_month",
}
_BANK = {"bank_number", "bank_name", "branch_name", "phone", "BB"}
_TAX = {"tax_type", "document_number", "phone", "AU", "AV", "AW", "AX", "AY", "AZ", "BA"}
_REQUIRED = {
    "BANK": {"bank_number", "bank_name", "BB"},
    "TAX": {"document_number", "AU", "AV", "AW", "AX", "AY", "AZ"},
}
_TAX_TYPE = {"工资薪金": "W", "连续劳务": "C", "非连续劳务": "N"}


def _fields(raw, kind):
    if not isinstance(raw, list) or not raw:
        raise ValueError
    allowed = _COMMON | (_BANK if kind == "BANK" else _TAX)
    keys = set()
    titles = set()
    for f in raw:
        if not isinstance(f, dict) or f.keys() != {"key", "title"} or f["key"] not in allowed:
            raise ValueError
        if not isinstance(f["title"], str) or not f["title"].strip() or len(f["title"]) > 80:
            raise ValueError
        if f["key"] in keys or f["title"] in titles:
            raise ValueError
        keys.add(f["key"])
        titles.add(f["title"])
    if not _REQUIRED[kind] <= keys:
        raise ValueError
    return raw


def configuration(kind):
    root = getattr(settings, "PAYROLL_FINAL_EXPORT_CONFIG", None)
    if root is None:
        root = os.getenv("PAYROLL_FINAL_EXPORT_CONFIG", "")
    try:
        if isinstance(root, str):
            root = json.loads(root)
        conf = root[kind]
        if not isinstance(conf, dict) or set(conf) - {
            "approval_ref",
            "layout",
            "fields",
            "templates",
        }:
            raise ValueError
        if (
            not isinstance(conf["approval_ref"], str)
            or not conf["approval_ref"].strip()
            or conf["layout"] not in ("FILES", "SHEETS")
        ):
            raise ValueError
        _fields(conf["fields"], kind)
        for group, raw in conf.get("templates", {}).items():
            pattern = (
                r"[1-9][0-9]*" if kind == "BANK" else r"[1-9][0-9]*:(工资薪金|连续劳务|非连续劳务)"
            )
            if not re.fullmatch(pattern, group):
                raise ValueError
            _fields(raw, kind)
        return conf
    except (KeyError, AttributeError, TypeError, ValueError):
        raise HttpError(409, "该类正式底表缺少有效的财务核准配置；未使用默认模板") from None


def _amount(value):
    try:
        amount = Decimal(str(value))
        if not amount.is_finite():
            raise ValueError
        return amount
    except (InvalidOperation, ValueError):
        raise FileUnavailable("INCOMPLETE_ALLOCATION") from None


def _groups(snap, kind, conf, identities):
    groups = defaultdict(list)
    names = {}
    for row in snap["rows"]:
        parts = row.get("settlement_allocations", {}).get(kind)
        if not isinstance(parts, list) or not parts:
            raise FileUnavailable("MISSING_ALLOCATION")
        sums = defaultdict(Decimal)
        totals = {"BB"} if kind == "BANK" else {"AU", "AV", "AW", "AX", "AY", "AZ"}
        for part in parts:
            eid, name = part.get("entity_id"), part.get("entity_name")
            if (
                not isinstance(eid, int)
                or eid < 1
                or not name
                or names.setdefault(eid, name) != name
            ):
                raise FileUnavailable("INCOMPLETE_ALLOCATION")
            tax_type = part.get("tax_type", "") if kind == "TAX" else ""
            if kind == "TAX" and tax_type not in _TAX_TYPE:
                raise FileUnavailable("UNKNOWN_TAX_TYPE")
            key = f"{eid}:{tax_type}" if kind == "TAX" else str(eid)
            fields = conf.get("templates", {}).get(key, conf["fields"])
            cols = part.get("columns") or {}
            for col in totals:
                sums[col] += _amount(cols.get(col))
            if kind == "BANK" and _amount(cols["BB"]) < 0:
                raise FileUnavailable("NEGATIVE_PAYMENT")
            if (
                kind == "TAX"
                and "BA" in {f["key"] for f in fields}
                and _amount(cols.get("BA"))
                != sum(_amount(cols.get(k)) for k in ("AV", "AW", "AX", "AY", "AZ"))
            ):
                raise FileUnavailable("UNBALANCED_ALLOCATION")
            identity = identities.get(row["person_id"], {})
            safe_meta = {
                "name": row["name"],
                "employee_no": row["employee_no"],
                "department": row.get("department", ""),
                "month": snap["month"],
                "entity_id": str(eid),
                "tax_fee_month": row.get("fee_months", {}).get("tax"),
                "social_fee_month": row.get("fee_months", {}).get("social"),
                "fund_fee_month": row.get("fee_months", {}).get("fund"),
                "entity_name": name,
                "tax_type": tax_type,
                "bank_name": row.get("bank_name", ""),
                "branch_name": row.get("branch_name", ""),
            }
            values = []
            for f in fields:
                k = f["key"]
                if k in {"bank_number", "document_number", "phone"}:
                    value = identity.get(k)
                    if not isinstance(value, str) or not value.strip() or "*" in value:
                        raise FileUnavailable("MISSING_FROZEN_IDENTITY")
                elif k in NUMERIC:
                    value = excel_number(_amount(cols.get(k)))
                else:
                    value = safe_meta[k]
                    if k == "bank_name" and not value:
                        raise FileUnavailable("MISSING_FROZEN_BANK")
                values.append(value)
            groups[eid, name, tax_type, tuple(f["title"] for f in fields)].append(values)
        if any(sums[k] != _amount(row["columns"].get(k)) for k in totals):
            raise FileUnavailable("UNBALANCED_ALLOCATION")
    if not groups:
        raise FileUnavailable("EMPTY_SCOPE")
    return groups


@sensitive_variables()
def settlement_file(snap, kind, conf, identities):
    groups = _groups(snap, kind, conf, identities)
    sheets = conf["layout"] == "SHEETS"
    out = BytesIO()
    book = Workbook()
    book.remove(book.active)
    archive = None if sheets else ZipFile(out, "w", ZIP_DEFLATED)
    try:
        for (eid, name, tax_type, titles), values in sorted(groups.items()):
            # ID 和税类代码在开头，名称即使重名或截断也不产生重复的 Sheet 或路径。
            tag = f"{eid}-{_TAX_TYPE[tax_type]}" if tax_type else str(eid)
            label = re.sub(r"[^\w\-]", "_", name)
            title = f"{tag}-{tax_type}{label}"[:31]
            if sheets:
                ws = book.create_sheet(title)
            else:
                book = Workbook()
                ws = book.active
                ws.title = title
            excel_row(ws, list(titles), header=True)
            for row in values:
                excel_row(ws, row)
            if archive is not None:
                archive.writestr(title + ".xlsx", workbook_bytes(book))
    finally:
        if archive is not None:
            archive.close()
    stem = f"{kind.lower()}-{snap['month']}-v{snap['version']}"
    return (stem + ".xlsx", workbook_bytes(book)) if sheets else (stem + ".zip", out.getvalue())
