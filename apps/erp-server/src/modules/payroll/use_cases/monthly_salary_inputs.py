"""二期单向读取已确认供数，不建一期影子表，不接受 API 传入上游金额。"""

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction

from erp_server.cli_helpers import facts_digest

from .monthly_salary_formulas import prorated_allowance, salary_totals, taxable_salary
from .salary_precision import _Quotient, cents_half_up, exact_amount
from .salary_source_details import DETAIL_FIELD, normalize_source_rows, social_fee_month

# 这是新供数契约，不是已部署声明。各模块须在其 services.py 发布读口，尚未交付时不尝试其他来源。
PORTS = {
    "benefits": (
        "confirmed_benefits_for_monthly_salary",
        ("AJ", "AK", "commute_eligible", "retention_eligible", "trainee_eligible"),
    ),
    "performance": ("confirmed_performance_for_monthly_salary", ("AH", "AI")),
    "training": ("confirmed_training_for_monthly_salary", ("AO",)),
    "insurance": ("confirmed_social_for_monthly_salary", ("AW", "AX", "AY")),
}
EARNINGS = tuple(f"A{suffix}" for suffix in "ABCDEFGHIJKLMNOPQRST" if suffix != "M")
DEDUCTIONS = ("AV", "AW", "AX", "AY", "AZ")


@dataclass
class SourceInputs:
    values: dict = field(default_factory=dict)
    references: dict = field(default_factory=dict)
    basis_digests: dict = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)
    blocked_sources: set[str] = field(default_factory=set)


def _money(value):
    if isinstance(value, bool) or not isinstance(value, (str, Decimal, int)):
        return None
    try:
        amount = Decimal(value)
    except InvalidOperation:
        return None
    if (
        not amount.is_finite()
        or amount < 0
        or amount >= 10**14
        or len(amount.as_tuple().digits) > 38
        or amount.as_tuple().exponent < -48
    ):
        return None
    return amount


def confirmed_source_inputs(month, person_ids):
    """只取明确归属本月、已确认且可追到批次和版本的事实。缺行和缺列均保持未知。"""
    from .. import services

    ids = frozenset(person_ids)
    result = {pid: SourceInputs() for pid in ids}
    if not ids:
        return result
    for group, (name, allowed) in PORTS.items():
        # 四个读口都属于本模块的受控服务，不接收客户端选择的函数或地址。
        reader = getattr(services, name)
        data = reader(month=month, person_ids=ids)
        if isinstance(data, dict) and data.get("state") in {"INVALID", "UNAVAILABLE"}:
            for target in result.values():
                target.issues.append(f"{group} 已配置的发布件不可读或校验失败，不采用其金额")
                if group in DETAIL_FIELD and data["state"] == "INVALID":
                    target.blocked_sources.add(group)
        if (
            not isinstance(data, dict)
            or data.get("state") != "CONFIRMED"
            or data.get("salary_month") not in (month, month.strftime("%Y-%m"))
        ):
            continue
        ref, version, rows = data.get("source_ref"), data.get("version"), data.get("rows")
        if (
            not isinstance(ref, str)
            or not ref.strip()
            or len(ref) > 128
            or type(version) is not int
            or version < 1
            or not isinstance(rows, dict)
        ):
            continue
        if group in DETAIL_FIELD:
            try:
                rows = normalize_source_rows(group, month.strftime("%Y-%m"), rows)
                if group == "insurance":
                    fee = social_fee_month(month, data.get("fee_month"), data.get("mapping_ref"))
            except ValueError:
                for target in result.values():
                    target.issues.append(f"{group} 核准明细或月份无法核验")
                    target.blocked_sources.add(group)
                continue
        for pid, target in result.items():
            if conflict := data.get("blocked_people", {}).get(pid):
                target.issues.append(f"{group}：{conflict}")
                target.blocked_sources.add(group)
            row = rows.get(pid)
            if not isinstance(row, dict):
                continue
            accepted = {}
            for k in allowed:
                v = row.get(k)
                if k.endswith("_eligible"):
                    if type(v) is bool:
                        accepted[k] = v
                elif (amount := _money(v)) is not None:
                    if group == "insurance" and amount != amount.quantize(Decimal("0.01")):
                        continue
                    if group == "performance":
                        pair = (data.get("exact_rows") or {}).get(pid, {}).get(k)
                        if (
                            isinstance(pair, list)
                            and len(pair) == 2
                            and all(type(x) is int for x in pair)
                            and pair[0] >= 0
                            and pair[1] > 0
                        ):
                            frac = Fraction(pair[0], pair[1])
                            with localcontext(prec=38):
                                display = Decimal(frac.numerator) / Decimal(frac.denominator)
                            if display == amount or cents_half_up(frac) == amount:
                                amount = _Quotient(amount, frac)
                    accepted[k] = amount
            if accepted:
                target.values.update(accepted)
                row_ver = (data.get("row_versions") or {}).get(pid, version)
                if type(row_ver) is not int or row_ver < 1:
                    row_ver = version
                target.references[group] = f"{ref}@{row_ver}"
                if group == "performance":
                    target.basis_digests["performance"] = (data.get("basis_digests") or {}).get(
                        pid
                    ) or facts_digest(
                        [
                            ref,
                            {k: str(exact_amount(val)) for k, val in sorted(accepted.items())},
                        ]
                    )
                if group == "insurance":
                    target.references["social_fee_month"] = fee.strftime("%Y-%m")
                    target.references["social_mapping"] = data["mapping_ref"]
                    if isinstance(data.get("source_digest"), str):
                        target.basis_digests["insurance"] = data["source_digest"]
    return result


def finish_trial_columns(
    columns,
    facts,
    adjustment,
    deductions,
    issues,
    *,
    eligible_period,
    labor_wages=(),
    split_tax=None,
    retention_standard=None,
):
    """先出 AU 再用已确认 AV/AZ 和映射过的五险出 BB。缺少来源不折算为零。

    retention_standard：当月稳岗月标准额（调用方按工资月解析一次传入）；不传时沿用 500。
    """
    for k, value in facts.values.items():
        if not k.endswith("_eligible"):
            columns[k] = value if isinstance(value, _Quotient) else format(value, "f")
    for col, flag in (("AL", "commute_eligible"), ("AN", "retention_eligible")):
        if flag not in facts.values:
            continue
        try:
            if not facts.values[flag]:
                result = Decimal(0)
            elif col == "AN" and columns[col] is None:
                issues.append("稳岗资格已达标，但本月档案入档事实不足，不自动发放。")
                continue
            elif columns["L"] is not None and columns["O"] is not None:
                standard = {}
                if col == "AN" and retention_standard is not None:
                    standard = {"monthly_amount": retention_standard}
                result = prorated_allowance(
                    eligible=True, required_days=columns["L"], paid_days=columns["O"], **standard
                )
            else:
                continue
            if columns[col] is not None and Decimal(columns[col]) != result:
                columns[col] = None
                issues.append(f"{col} 资格与档案不一致，待核对")
            else:
                columns[col] = result  # 循环小数保留精确分子/分母至 AU 结算。
        except ValueError:
            issues.append(f"{col} 折算缺少有效出勤依据")
    if "trainee_eligible" in facts.values:
        columns["AP"] = "200.00" if facts.values["trainee_eligible"] else "0.00"
    if adjustment is not None:
        columns.update(adjustment["amounts"])
    for key in ("AV", "AZ"):
        if deductions.get(key) is not None:
            columns[key] = format(deductions[key], ".2f")
    missing = [k for k in (*EARNINGS, *DEDUCTIONS) if columns[k] is None]
    if not eligible_period:
        for k in ("AH", "AI"):
            if isinstance(columns.get(k), Decimal):
                columns[k] = format(columns[k], "f")
        return missing
    if not any(columns[k] is None for k in EARNINGS):
        try:
            columns["AU"] = format(taxable_salary(columns), ".2f")
        except ValueError as err:
            issues.append(str(err))
    if labor_wages and (columns["AU"] is None or {Decimal(columns["AU"])} != set(labor_wages)):
        # 旧税单是真实已确认事实，不改台账；但无证件匹配的工资依据已经失效，不能据此继续试算实发。
        columns["AV"] = None
        if "AV" not in missing:
            missing.append("AV")
        issues.append("已确认劳务税单的报酬与本次报税工资不符，须重新核对；原批次保留。")
    if split_tax is not None and (
        split_tax.get("issue")
        or split_tax.get("av") is None
        or columns["AU"] is None
        or Decimal(columns["AU"]) != split_tax.get("expected_au")
    ):
        columns["AV"] = None
        if "AV" not in missing:
            missing.append("AV")
        issues.append(
            split_tax.get("issue")
            or "分主体税单不齐或工资和归属依据已经变化，不能汇总个税或以豁免替代。"
        )
    if all(columns[k] is not None for k in DEDUCTIONS):
        subtotal = sum((Decimal(columns[k]) for k in DEDUCTIONS), Decimal(0))
        if subtotal == subtotal.quantize(Decimal(".01")):
            columns["BA"] = format(subtotal, ".2f")
        else:
            issues.append("代缴小计不是整分，不能自动勾稽")
    if not missing and columns["AU"] is not None and columns["BA"] is not None:
        try:
            columns.update({k: format(v, ".2f") for k, v in salary_totals(columns).items()})
        except ValueError as err:
            issues.append(str(err))
    for k in ("AH", "AI"):
        if isinstance(columns.get(k), Decimal):
            columns[k] = format(columns[k], "f")
    return missing
