"""核准发布件中的原始审批明细和五险实缴明细。此处只校验证据，不读写数据库。"""

import re
from datetime import date
from decimal import Decimal, InvalidOperation

SOCIAL_COLUMNS = ("AW", "AX", "AY", "employer_social")
DETAIL_FIELD = {"benefits": "special_details", "insurance": "payment_details"}
SOURCE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")


def one_time_month_status(first, month):
    if first is None:
        return "PENDING_EFFECTIVE", "一次性专项审批缺少核准发放月"
    if month < first:
        return "PENDING_EFFECTIVE", f"尚未到达首期发放月（{first:%Y-%m}）"
    if month > first:
        return "EXPIRED_STOPPED", f"一次性补贴归属月为 {first:%Y-%m}，已过归属月"
    return "ACTIVE", "一次性补贴归属当月有效"


def _cents(value):
    if isinstance(value, bool) or not isinstance(value, (str, Decimal, int)):
        raise ValueError("明细缺少按分核定的金额")
    try:
        amount = Decimal(value)
        if (
            amount.is_finite()
            and 0 <= amount < 10**14
            and amount == amount.quantize(Decimal(".01"))
        ):
            return amount.quantize(Decimal(".01"))
    except InvalidOperation:
        pass
    raise ValueError("明细金额未精确到分或超出范围")


def _source_id(value):
    if not isinstance(value, str) or not SOURCE_ID.fullmatch(value):
        raise ValueError("缺少稳定的原始明细标识")
    return value


def approval_key(detail):
    instance = _source_id(detail.get("instance_code"))
    indices = (detail.get("detail_index"), detail.get("beneficiary_index"))
    if any(type(n) is not int or not 0 <= n < 2**31 for n in indices):
        raise ValueError("专项审批缺少明细序号或受益人序号")
    return f"{instance}:{indices[0]}:{indices[1]}"


def social_fee_month(month, fee, mapping_ref):
    if not isinstance(mapping_ref, str) or not mapping_ref.strip() or len(mapping_ref) > 128:
        raise ValueError("五险缺少费款月映射依据")
    if isinstance(fee, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}", fee):
        fee = date.fromisoformat(f"{fee}-01")
    if (
        type(fee) is not date
        or fee.day != 1
        or (fee.year - month.year) * 12 + fee.month - month.month not in (0, 1)
    ):
        raise ValueError("五险费款月须为工资月或次月")
    return fee


def _special_details(row, period, details):
    amount = _cents(row["AK"]) if "AK" in row else None
    total = Decimal(0)
    by_key = {}
    for d in details:
        if not isinstance(d, dict) or d.keys() != {
            "instance_code",
            "detail_index",
            "beneficiary_index",
            "kind",
            "payout_month",
            "amount",
        }:
            raise ValueError("专项审批明细格式无效")
        key = approval_key(d)
        value = _cents(d["amount"])
        if (
            key in by_key
            or d["kind"] not in ("ONE_TIME", "RECURRING")
            or d["payout_month"] != period
            or value <= 0
        ):
            raise ValueError("专项明细重复、发放月不符或金额无效")
        by_key[key] = {**d, "amount": format(value, ".2f")}
        total += value
    if (details and amount is None) or (amount is not None and amount != total):
        raise ValueError("专项审批明细合计与 AK 不符")
    return by_key


def _insurance_details(row, details):
    columns = {c for c in SOCIAL_COLUMNS if c in row}
    totals = dict.fromkeys(columns, Decimal(0))
    by_key = {}
    for d in details:
        if not columns or not isinstance(d, dict) or d.keys() != columns | {"detail_id"}:
            raise ValueError("五险实缴明细与发布列不符")
        key = _source_id(d["detail_id"])
        if key in by_key:
            raise ValueError("五险实缴明细重复")
        normalized = {"detail_id": key}
        for c in columns:
            value = _cents(d[c])
            normalized[c] = format(value, ".2f")
            totals[c] += value
        by_key[key] = normalized
    if any(_cents(row[c]) != total for c, total in totals.items()):
        raise ValueError("五险实缴明细合计与发布金额不符")
    return by_key


def normalize_source_rows(group, period, rows):
    """整件校验，防止同一原始明细出现在不同人员或查询页。显式零额可没有明细。"""
    field = DETAIL_FIELD[group]
    normalized, seen = {}, set()
    for pid, row in rows.items():
        if not isinstance(row, dict):
            raise ValueError("来源人员行须为字段映射")
        details = row.get(field, [])
        if not isinstance(details, list):
            raise ValueError("来源明细须为列表")
        by_key = (
            _special_details(row, period, details)
            if group == "benefits"
            else _insurance_details(row, details)
        )
        if not seen.isdisjoint(by_key):
            raise ValueError("同一明细不可分配给多个人员")
        seen.update(by_key)
        normalized[pid] = {**row, field: [by_key[k] for k in sorted(by_key)]}
    return normalized


def claim_modes(group, details):
    if group == "insurance":
        return {d["detail_id"]: False for d in details}
    return {approval_key(d): d["kind"] == "RECURRING" for d in details}


def may_reuse(owner, pid, month, source_month, recurring):
    person, first_month, first_source_month, originally_recurring = owner
    return (
        person == pid
        and originally_recurring == recurring
        and (recurring or (first_month, first_source_month) == (month, source_month))
    )


def conflicting_claims(keys, owners, month, source_month, competing_keys):
    blocked = {}
    for key, (pid, recurring) in keys.items():
        if key in owners:
            if not may_reuse(owners[key], pid, month, source_month, recurring):
                blocked[pid] = "来源明细既有认领的工资月、人员、费款月或领取方式不符"
        elif key in competing_keys:
            blocked[pid] = "相邻工资月的已核发布件重复引用同一笔五险实缴，须核对归属"
    return blocked


def legacy_may_overlap(group, snapshot, close_month, source_month):
    """旧锁账仅在能排除同项发放、同费款月实缴时放行，历史零额也须有证据。"""
    if not isinstance(snapshot, dict):
        return True
    cols = snapshot.get("columns")
    if not isinstance(cols, dict):
        cols = {}
    if group == "benefits":
        return not _known_zero(cols.get("AK"))
    # 同笔实缴只可能在这两个工资月使用。旧版可能已经反锁，仍须核对。
    delta = (source_month.year - close_month.year) * 12 + source_month.month - close_month.month
    if delta not in (0, 1):
        return False
    archived_fees = snapshot.get("fee_months") or {}
    refs = snapshot.get("source_refs") or {}
    if not isinstance(archived_fees, dict) or not isinstance(refs, dict):
        return True
    periods = {
        fee
        for fee in (archived_fees.get("social"), refs.get("social_fee_month"))
        if isinstance(fee, str) and fee
    }
    if len(periods) == 1:
        try:
            if social_fee_month(close_month, periods.pop(), "legacy") != source_month:
                return False
        except ValueError:
            pass
    costs = snapshot.get("cost_allocations")
    return not (
        all(_known_zero(cols.get(c)) for c in SOCIAL_COLUMNS[:3])
        and _known_zero(snapshot.get("company_borne_social"))
        and isinstance(costs, list)
        and costs
        and all(isinstance(c, dict) and _known_zero(c.get("employer_social")) for c in costs)
    )


def _known_zero(value):
    try:
        return _cents(value) == 0
    except ValueError:
        return False
