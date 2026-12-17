"""提成核算内核。按验收分摊明细计成本，先合成单项目，再分别算各角色。"""

from collections import defaultdict
from decimal import Decimal

from ninja.errors import HttpError

D = Decimal
ZERO = D(0)
ROLES = ("PM", "PA", "QA", "QC")


def text(x):
    if x is None:
        return None
    if x == 0:
        return "0"
    value = format(x, "f")
    return value.rstrip("0").rstrip(".") if "." in value else value


def unique(rows, key):
    result = {}
    for row in rows:
        k = key(row)
        if k in result:
            raise HttpError(422, "同一核算依据出现重复条目")
        result[k] = row
    return result


def tier(margin):
    if margin is None or margin < 0:
        return ZERO
    return D("0.03") if margin < D("0.20") else D("0.05") if margin <= D("0.30") else D("0.08")


def distribute(amount, weights):
    """有限精度尾数归最后一个正权重；各人（或各行）合计始终等于团队整笔。"""
    weights = {key: D(value) for key, value in sorted(weights.items()) if value > 0}
    total = sum(weights.values(), ZERO)
    result, used = {}, ZERO
    for i, (key, weight) in enumerate(weights.items(), 1):
        result[key] = amount - used if i == len(weights) else amount * weight / total
        used += result[key]
    return result


def prepare_lines(source, evidence):
    issues = list(source["issues"])
    lines = []
    if evidence.keys() - {r["subject"] for r in source["lines"]}:
        raise HttpError(422, "发布件含非本期开票或失败试标依据")
    for raw in source["lines"]:
        row = {
            **raw,
            "costs": dict(raw["costs"]),
            "sources": list(raw["sources"]),
            "issues": list(raw["issues"]),
        }
        supplement = evidence.get(row["subject"])
        if supplement:
            if any(supplement[k] != row[k] for k in ("project_id", "period_start", "period_end")):
                raise HttpError(422, "核定成本发布件与实际项目或验收/试标期间不符")
            for key, value in supplement["costs"].items():
                n = D(value)
                if row["costs"][key] is not None and row["costs"][key] != n:
                    raise HttpError(409, "发布件与已有经营或付款事实不一致，不能覆盖")
                row["costs"][key] = n
            row["sources"].append(
                f"cost:{supplement['source_ref']}:{supplement['basis']}:{supplement['digest']}"
            )
        missing = [k for k, v in row["costs"].items() if v is None]
        if missing:
            row["issues"].append("缺少核定成本：" + "、".join(missing))
        if (
            not row["period_start"]
            or not row["period_end"]
            or row["period_start"] > row["period_end"]
        ):
            row["issues"].append("缺少有效的验收/试标交付期间")
        share = row["cost_share"]
        row["basis_costs"] = {k: text(v) for k, v in row["costs"].items()}
        row["costs"] = {
            k: v * share if v is not None and share is not None else None
            for k, v in row["costs"].items()
        }
        income = row["income"]
        row["profit"] = (
            income - sum(row["costs"].values())
            if income is not None and all(v is not None for v in row["costs"].values())
            else None
        )
        row["margin"] = row["profit"] / income if income and row["profit"] is not None else None
        issues.extend(f"{row['line']}（{row['project_name']}）：{item}" for item in row["issues"])
        lines.append(row)
    return lines, issues


def _project_view(rows):
    def add(key):
        return sum((r[key] for r in rows), ZERO) if all(r[key] is not None for r in rows) else None

    income, profit = add("income"), add("profit")
    first = rows[0]
    return dict(
        project_id=first["project_id"],
        name=first["project_name"],
        parent_id=first["parent_id"],
        parent_name=first["parent_name"],
        income=income,
        profit=profit,
        margin=profit / income if income and profit is not None else None,
    )


def _quality_weights(rows, people):
    facts = {f[0]: f for row in rows for f in row["quality"]}
    quantities, days = defaultdict(list), defaultdict(set)
    for _, pid, day, quantity in facts.values():
        quantities[pid].append(D(quantity) if quantity is not None else None)
        days[pid].add(day)
    if people and all(
        quantities[pid] and all(q is not None and q >= 0 for q in quantities[pid]) for pid in people
    ):
        qty = {pid: sum(quantities[pid]) for pid in people}
        if sum(qty.values()) > 0:
            return qty, "有效质检产出量"
    if people and all(days[pid] for pid in people):
        return {pid: len(days[pid]) for pid in people}, "有质检作业的不同日期"
    return {pid: 1 for pid in people}, "质检团队均分"


def _weights(rows, role, override):
    if override:
        weights = unique(override["shares"], lambda r: r["person_id"])
        weights = {pid: D(r["percent"]) for pid, r in weights.items()}
        if sum(weights.values()) != 100 or any(v <= 0 for v in weights.values()):
            raise HttpError(422, "共同负责的每份比例必须为正、合计必须为 100%")
        return weights, "财务拆分：" + override["basis"]
    people = {pid for row in rows for pid in row["roles"][role]}
    if role == "QC":
        return _quality_weights(rows, people)
    return {pid: 1 for pid in people}, "权威项目责任人" if role == "PM" else "角色团队均分"


def calculate(lines, inputs, opening_for, issues):
    by_project = defaultdict(list)
    for row in lines:
        by_project[row["project_id"]].append(row)
    splits = unique(inputs["splits"], lambda x: (x["project_id"], x["role"]))
    exceptions = unique(inputs["quality_exceptions"], lambda x: (x["project_id"], x["person_id"]))
    if {p for p, _ in [*splits, *exceptions]} - by_project.keys():
        raise HttpError(422, "拆分或质检特批没有对应的本期项目")
    projects, losses, allocations = [], [], []
    pm_lines = defaultdict(list)
    incomplete_pms = set()
    amounts = defaultdict(lambda: defaultdict(Decimal))
    for project_id, rows in by_project.items():
        p = _project_view(rows)
        projects.append(p)
        for row in rows:
            weight, basis = _weights([row], "PM", splits.get((project_id, "PM")))
            if not weight:
                issues.append(f"{row['line']}：缺少可核实名下 PM；请核对交接快照或有据拆分")
                continue
            if row["profit"] is None or row["income"] is None:
                incomplete_pms.update(weight)
                continue
            revenue = distribute(row["income"], weight)
            for pid, profit in distribute(row["profit"], weight).items():
                pm_lines[pid].append((row, revenue[pid], profit, basis))
        profit, margin = p["profit"], p["margin"]
        if profit is None:
            continue
        eligible = max(profit, ZERO)
        pools = {
            "PA": eligible * D("0.03"),
            "QA": 300 * min(max(margin or ZERO, ZERO) / D("0.3"), 1),
            "QC": eligible * D("0.01"),
        }
        shares, notes = {}, {}
        for role in pools:
            weights, note = _weights(rows, role, splits.get((project_id, role)))
            shares[role] = distribute(pools[role], weights)
            if role == "QC":
                # 也包括有资质但当期分配权重为零的质检人员。
                for pid in weights:
                    shares[role][pid] = (
                        max(shares[role].get(pid, ZERO), D(100)) if profit > 0 else ZERO
                    )
            notes[role] = note
        for pr, pid in exceptions:
            if pr != project_id:
                continue
            if profit >= 0 or pid not in shares["QC"]:
                raise HttpError(422, "亏损特批 100 元只允许已参与该亏损项目质检的人")
            shares["QC"][pid] = D(100)
        for pid in shares["QA"].keys() & shares["QC"].keys():
            lower = "QC" if shares["QA"][pid] >= shares["QC"][pid] else "QA"
            shares[lower][pid] = ZERO
        for role, people in shares.items():
            for pid, total in people.items():
                amount_rows = [
                    r for r in rows if (project_id, role) in splits or pid in r["roles"][role]
                ]
                weights = {r["line"]: r["income"] or ZERO for r in amount_rows}
                if not any(weights.values()):
                    weights = {k: 1 for k in weights}
                pieces = distribute(total, weights)
                note = notes[role]
                if pid in shares["QA"] and pid in shares["QC"] and role in {"QC", "QA"}:
                    note += "；QA/质检兼任就高"
                if role == "QC" and (project_id, pid) in exceptions:
                    note += "；亏损质检审批：" + exceptions[project_id, pid]["approval_ref"]
                for row in amount_rows:
                    allocations.append(
                        _allocation(row, pid, role, pieces.get(row["line"], ZERO), note)
                    )
                amounts[pid][role] += total
    for pid, rows in sorted(pm_lines.items()):
        if pid in incomplete_pms:
            continue  # 同一 PM 的缺项不能从分子或分母中丢弃后再报出一个假档位。
        income = sum(r[1] for r in rows)
        profit = sum(r[2] for r in rows)
        mpr = profit / income if income else None
        rate = tier(mpr)
        opening, source = opening_for(pid)
        closing = money = offset = None
        if opening is None:
            issues.append(f"人员 #{pid} 缺少核定期初亏损余额（包括显式零）")
        else:
            closing = max(opening - profit, ZERO)
            offset = min(opening, max(profit, ZERO))
            money = max(profit - opening, ZERO) * rate
            amounts[pid]["PM"] += money
            # 先算个人档和抵扣，再把实得分回正贡献行；负利润从未被排出个人 MPR。
            parts = distribute(money, {r[0]["line"]: max(r[2], ZERO) for r in rows})
            for row, _, part_profit, basis in rows:
                allocations.append(
                    _allocation(
                        row,
                        pid,
                        "PM",
                        parts.get(row["line"], ZERO),
                        f"{basis}；个人归属利润 {text(part_profit)}",
                    )
                )
        losses.append(
            dict(
                person_id=pid,
                opening=text(opening),
                profit=text(profit),
                offset=text(offset),
                closing=text(closing),
                rate=text(rate),
                mpr=text(mpr),
                commission=text(money),
                basis=source,
            )
        )
    return projects, losses, allocations, amounts


def _allocation(row, pid, role, amount, basis):
    return {
        "source": row["source"],
        "line": row["line"],
        "project_id": row["project_id"],
        "role": role,
        "person_id": pid,
        "amount": text(amount),
        "basis": basis,
    }
