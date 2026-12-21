"""仅按单个发薪主体和指定归档输出固定四列，明文卡号不进入核对数据。"""

import re
from decimal import Decimal

from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError
from openpyxl import Workbook

from .payslip_files import excel_number, excel_row, workbook_bytes

HEADERS = ("人员姓名", "银行", "卡号", "金额")


def validate_card(number, tail):
    return bool(
        re.fullmatch(r"[0-9]{12,32}", number or "")
        and re.fullmatch(r"[0-9]{4}", tail or "")
        and number.endswith(tail)
    )


def bank_options_for_snapshot(snap, allowed, *, historical=False, trial=False):
    options = {}
    unassigned = False
    seen = set()
    for row in snap["rows"]:
        parts = row.get("settlement_allocations", {}).get("BANK")
        if not parts:
            unassigned = True
            continue
        pid = row["person_id"]
        for part in parts:
            entity_id = part["entity_id"]
            if entity_id not in allowed:
                continue
            option = options.setdefault(
                entity_id,
                {
                    "entity_id": entity_id,
                    "entity_name": part["entity_name"],
                    "month": snap["month"],
                    "version": snap["version"],
                    "close_id": None if trial else snap["id"],
                    "calculation_id": snap["id"] if trial else None,
                    "historical": historical,
                    "issues": [],
                    "rows": [],
                },
            )
            cols = row["columns"]
            amount = Decimal(cols["BB"])
            tail = row.get("bank_last4") or ""
            name = (cols.get("E") or "").strip()
            bank = (row.get("bank_name") or "").strip()
            issues = []
            if (
                len(parts) != 1
                or (entity_id, pid) in seen
                or row.get("entity_id", entity_id) != entity_id
            ):
                issues.append("发薪主体或人员不唯一")
            if not name or name != row["name"].strip():
                issues.append("姓名缺失或不一致")
            if not bank:
                issues.append("银行名称缺失")
            if not re.fullmatch(r"[0-9]{4}", tail):
                issues.append("发薪卡号不完整")
                tail = ""
            if (
                amount < 0
                or amount != Decimal(part["columns"]["BB"])
                or amount != Decimal(cols["AU"]) - Decimal(cols["AS"]) - Decimal(cols["BA"])
                or amount != amount.quantize(Decimal("0.01"))
                or isinstance(excel_number(amount), str)
            ):
                issues.append("实发金额与 BB 不符或精度异常")
            seen.add((entity_id, pid))
            if issues:
                option["issues"].append(f"{row['employee_no']} {name}：" + "、".join(issues))
            option["rows"].append(
                {
                    "person_id": pid,
                    "employee_no": row["employee_no"],
                    "name": name,
                    "bank_name": bank,
                    "bank_last4": tail,
                    "amount": format(amount, ".2f"),
                }
            )
    for option in options.values():
        if unassigned:
            option["issues"].append("本月存在发薪主体缺失人员，请核对")
        option["people"] = len(option["rows"])
        option["total"] = format(sum(Decimal(r["amount"]) for r in option["rows"]), ".2f")
    return options


def bank_selection(snap, entity_id):
    option = bank_options_for_snapshot(snap, {entity_id}).get(entity_id)
    if not option:
        raise HttpError(409, "当前版本未找到该主体的发薪人员")
    if option["issues"]:
        raise HttpError(409, "；".join(option["issues"]))
    return option


@sensitive_variables()
def bank_file(snap, entity_id, identities):
    option = bank_selection(snap, entity_id)
    book = Workbook()
    ws = book.active
    ws.title = "发薪表"
    ws.column_dimensions["C"].width = 35
    ws.column_dimensions["D"].width = 18
    excel_row(ws, HEADERS, header=True)
    for row in option["rows"]:
        card = identities.get(row["person_id"], {}).get("bank_number")
        if not validate_card(card, row["bank_last4"]):
            raise HttpError(409, f"人员 #{row['person_id']} 的归档发薪卡缺失或不完整")
        excel_row(ws, (row["name"], row["bank_name"], card, Decimal(row["amount"])))
        ws.cell(ws.max_row, 3).number_format = "@"
        ws.cell(ws.max_row, 4).number_format = "0.00"
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", option["entity_name"])[:70]
    return f"发薪表-{name}-{entity_id}-{snap['month']}-V{snap['version']}.xlsx", workbook_bytes(
        book
    )
