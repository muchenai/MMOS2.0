"""责任险账单属于单位成本。没有实际确认过的金额不返回零，更不能进入员工代扣。"""

import csv
from datetime import timedelta
from decimal import Decimal
from io import BytesIO, StringIO
from zipfile import BadZipFile, ZipFile

from django.db.models import F, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError
from openpyxl import load_workbook

from ..models import PayrollEntity
from ..models.benefit_coverage import CoverageBill, CoverageBillLine, CoverageProfile, CoverageTask
from .coverage_common import MAX_ROWS, money, month_start, outcome, period, policy, signature
from .coverage_history import history


def bill_policy(month, entity_id, *, require_template=False):
    cfg = policy("LIABILITY", month)
    if (
        entity_id not in cfg["source_entities"].values()
        or not PayrollEntity.objects.filter(pk=entity_id, is_enabled=True).exists()
    ):
        raise HttpError(409, "本月实际投保主体未经确认")
    if cfg.get("billing_mode") not in ("FIXED", "ITEMIZED_ACTUAL") or cfg.get(
        "refund_mode"
    ) not in ("SAME_MONTH_ACTUAL", "NEXT_MONTH_CREDIT", "CALENDAR_PRORATA"):
        raise HttpError(409, "本月计费或退费方式未经确认")
    if cfg["refund_mode"] == "CALENDAR_PRORATA" and (
        cfg["billing_mode"] != "FIXED"
        or cfg.get("refund_starts") not in ("STOP_DAY", "DAY_AFTER_STOP")
    ):
        raise HttpError(409, "按天退费须先核定月单价、日历天分母和退保当日是否计费")
    if type(cfg.get("cutoff_day")) is not int or not 1 <= cfg["cutoff_day"] <= 31:
        raise HttpError(409, "本月账单截止日未经确认")
    if cfg["billing_mode"] == "FIXED":
        if not cfg.get("monthly_premium"):
            raise HttpError(409, "本月人均保费未经确认")
        money(cfg["monthly_premium"])
    if require_template:
        cols = cfg.get("bill_columns")
        if (
            not isinstance(cols, dict)
            or set(cols) != {"employee_no", "premium", "refund"}
            or not all(isinstance(v, str) and v.strip() for v in cols.values())
            or len(set(cols.values())) != 3
        ):
            raise HttpError(409, "月账样板字段未经确认")
    return cfg


def bill_scope(month, entity, cfg):
    current = history("LIABILITY", month, entity_id=entity)
    previous = (
        history("LIABILITY", period(month - timedelta(days=1)), entity_id=entity)
        if cfg["refund_mode"] == "NEXT_MONTH_CREDIT"
        else {}
    )
    result = {}
    for k, row in current.items():
        refundable = (
            previous.get(k, {}) if cfg["refund_mode"] == "NEXT_MONTH_CREDIT" else row
        ).get("stopped", False)
        if row["active"] or row["started"] or row["stopped"] or refundable:
            result[row["profile_id"]] = (
                row["active"],
                refundable,
                row["refs"],
                row["active"] or row["started"] or row["stopped"],
            )
    return result


def decode_bill(body, filename, cfg):
    if filename.lower().endswith(".csv"):
        try:
            rows = list(csv.reader(StringIO(body.decode("utf-8-sig")), strict=True))
        except (UnicodeError, ValueError, csv.Error):
            raise HttpError(422, "无效 UTF-8 CSV 账单") from None
    elif filename.lower().endswith(".xlsx"):
        try:
            with ZipFile(BytesIO(body)) as z:
                if (
                    len(z.infolist()) > 256
                    or sum(item.file_size for item in z.infolist()) > 16 * 1024 * 1024
                ):
                    raise ValueError
            book = load_workbook(BytesIO(body), read_only=True, data_only=False, keep_links=False)
            try:
                if len(book.worksheets) != 1:
                    raise ValueError
                sheet = book.worksheets[0]
                if not sheet.max_row or sheet.max_row > MAX_ROWS + 1 or sheet.max_column != 3:
                    raise ValueError
                rows = list(sheet.values)
            finally:
                book.close()
        except (BadZipFile, ValueError, KeyError, TypeError, OSError):
            raise HttpError(422, "工作簿不符合已核准的三列单表格式或超过限额") from None
    else:
        raise HttpError(422, "账单仅接受 UTF-8 CSV 或 XLSX")
    cols = cfg["bill_columns"]
    if (
        not rows
        or len(rows) > MAX_ROWS + 1
        or len(rows[0]) != 3
        or set(rows[0]) != set(cols.values())
    ):
        raise HttpError(422, "账单表头与版本化样板不符或行数超限")
    order = [rows[0].index(cols[k]) for k in ("employee_no", "premium", "refund")]
    result = []
    for idx, row in enumerate(rows[1:], 2):
        if not any(v not in (None, "") for v in row):
            continue
        if len(row) != 3 or not isinstance(row[order[0]], str):
            raise HttpError(422, f"第 {idx} 行工号不是完整文本或行宽不符")
        result.append(
            {
                "employee_no": row[order[0]].strip(),
                "premium": str(row[order[1]]),
                "refund": str(row[order[2]]),
            }
        )
    return result


def stage_bill(
    user,
    kind,
    *,
    month,
    entity_id,
    declared_premium,
    declared_refund,
    rows=None,
    body=None,
    filename="",
    fingerprint=None,
):
    m = month_start(month)
    cfg = bill_policy(m, entity_id, require_template=body is not None)
    if body is not None:
        rows = decode_bill(body, filename, cfg)
    if not isinstance(rows, list) or not 0 < len(rows) <= MAX_ROWS:
        raise HttpError(422, "每笔账单须提供 1 至 5000 行人员明细，不能按总额猜分")
    if CoverageBill.objects.filter(month=m, entity_id=entity_id, status="CONFIRMED").exists():
        raise HttpError(409, "本月本主体已归档账单")
    scope = bill_scope(m, entity_id, cfg)
    by_no = dict(
        CoverageProfile.objects.filter(pk__in=scope).values_list("person__employee_no", "pk")
    )
    seen, lines = set(), []
    for idx, r in enumerate(rows, 1):
        if hasattr(r, "model_dump"):
            r = r.model_dump()
        pid = by_no.get(r["employee_no"])
        if not pid or pid in seen:
            raise HttpError(409, f"第 {idx} 行工号不在该主体已办理月度名单内或重复")
        seen.add(pid)
        premium, refund = money(r["premium"]), money(r["refund"])
        active, refundable, refs, chargeable = scope[pid]
        if premium and not chargeable:
            raise HttpError(409, f"第 {idx} 行仅允许上月退费抵扣，本月无投保依据")
        if refundable and cfg["refund_mode"] == "CALENDAR_PRORATA":
            from calendar import monthrange
            from datetime import date
            from decimal import ROUND_HALF_UP

            stops = [
                date.fromisoformat(ref[4]) for ref in refs if ref[2] == "STOP" and ref[3] == str(m)
            ]
            if len(stops) != 1 or period(stops[0]) != m:
                raise HttpError(409, f"第 {idx} 行存在跨月或多段退保，不能套用单段退费规则")
            days = monthrange(m.year, m.month)[1]
            unused = days - stops[0].day + int(cfg["refund_starts"] == "STOP_DAY")
            due = (money(cfg["monthly_premium"]) * unused / days).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if due != refund:
                raise HttpError(409, f"第 {idx} 行退费与已核定的按天规则不符")
        if refund and not refundable:
            raise HttpError(409, f"第 {idx} 行退费缺少对应退保回执或归属月错误")
        if (
            cfg["billing_mode"] == "FIXED"
            and (active or premium)
            and premium != money(cfg["monthly_premium"])
        ):
            raise HttpError(409, f"第 {idx} 行保费与本月确认单价不符")
        lines.append(CoverageBillLine(profile_id=pid, premium=premium, refund=refund))
    if set(scope) - seen:
        raise HttpError(409, "月账遗漏当月应核对的在保或退费人员")
    total = sum((r.premium for r in lines), Decimal(0)), sum((r.refund for r in lines), Decimal(0))
    if total != (money(declared_premium), money(declared_refund)):
        raise HttpError(409, "人员缴费或退费合计与账单声明总额不符")
    source = fingerprint or signature(rows)
    bill = CoverageBill.objects.create(
        month=m,
        entity_id=entity_id,
        actor=user,
        source_kind="IMPORT" if body is not None else "MANUAL",
        source_digest=source,
        rule_digest=signature(cfg),
        roster_digest=signature(scope),
    )
    for r in lines:
        r.bill = bill
    CoverageBillLine.objects.bulk_create(lines)
    return outcome(bill, count=len(lines), fingerprint=source)


def confirm_bill(user, kind, *, bill_id, expected_version):
    bill = get_object_or_404(CoverageBill.objects.select_for_update(), pk=bill_id)
    cfg = bill_policy(bill.month, bill.entity_id, require_template=bill.source_kind == "IMPORT")
    if (
        bill.status != "REVIEW"
        or bill.version != expected_version
        or CoverageBill.objects.filter(
            entity_id=bill.entity_id, month=bill.month, status="CONFIRMED"
        ).exists()
    ):
        raise HttpError(409, "账单版本已改变或本月已确认")
    if (
        signature(cfg) != bill.rule_digest
        or signature(bill_scope(bill.month, bill.entity_id, cfg)) != bill.roster_digest
    ):
        raise HttpError(409, "月账底稿的配置或回执已变化，须重新登记")
    if CoverageTask.objects.filter(
        profile__kind="LIABILITY",
        profile__entity_id=bill.entity_id,
        batch_month__lte=bill.month,
        status__in=("PENDING", "FAILED", "SUBMITTED"),
    ).exists():
        raise HttpError(409, "尚有本月或更早的增减员未办理，不能确认账单")
    bill.confirmed_at, bill.confirmed_by, bill.status, bill.version = (
        timezone.now(),
        user,
        "CONFIRMED",
        bill.version + 1,
    )
    bill.save(update_fields=("confirmed_at", "confirmed_by", "status", "version"))
    return outcome(bill, count=bill.lines.count(), fingerprint=bill.source_digest)


def confirmed_employer_liability_amounts(month, entity_ids):
    q = CoverageBillLine.objects.filter(
        bill__status="CONFIRMED",
        bill__month=month_start(month),
        bill__entity_id__in=set(entity_ids),
    )
    return dict(
        q.values("bill__entity_id")
        .annotate(net=Sum(F("premium") - F("refund")))
        .values_list("bill__entity_id", "net")
    )


def estimated_employer_liability_amounts(month, entity_ids):
    """8-9 号当月责任险账单未确认前的回退基线：上月账单 → 在保人数×月单价 → 无在保人群置零。"""
    target_ids = [eid for eid in entity_ids if type(eid) is int and eid > 0]
    if not target_ids:
        return {}, {}
    m_start = month_start(month)
    prev_month = (m_start - timedelta(days=1)).replace(day=1)
    prior_confirmed = dict(
        CoverageBillLine.objects.filter(
            bill__status="CONFIRMED",
            bill__month=prev_month,
            bill__entity_id__in=target_ids,
        )
        .values("bill__entity_id")
        .annotate(net=Sum(F("premium") - F("refund")))
        .values_list("bill__entity_id", "net")
    )
    amounts, sources = {}, {}
    for eid, val in prior_confirmed.items():
        amounts[eid] = val
        sources[eid] = "雇主责任险：上月已确认月账基线"
    remaining = [eid for eid in target_ids if eid not in amounts]
    if not remaining:
        return amounts, sources
    premium = None
    try:
        cfg = policy("LIABILITY", m_start)
        if cfg.get("monthly_premium"):
            premium = money(cfg["monthly_premium"])
    except HttpError:
        premium = None
    for eid in remaining:
        active_count = CoverageProfile.objects.filter(
            kind="LIABILITY", entity_id=eid, state="ACTIVE"
        ).count()
        if active_count > 0 and premium is not None:
            amounts[eid] = premium * Decimal(active_count)
            sources[eid] = "雇主责任险：在保人数×核定月保费估算"
        elif (
            active_count == 0
            and not CoverageProfile.objects.filter(kind="LIABILITY", entity_id=eid).exists()
            and not CoverageTask.objects.filter(
                profile__kind="LIABILITY", profile__entity_id=eid, batch_month__lte=m_start
            ).exists()
        ):
            amounts[eid] = Decimal("0.00")
            sources[eid] = "雇主责任险：本主体无在保线下实习生置零"
    return amounts, sources
