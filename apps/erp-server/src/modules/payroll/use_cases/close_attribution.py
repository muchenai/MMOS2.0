"""配置化的工资归属、费款切点与分摊；无核准映射时不从姓名或主体名称推断。"""

import calendar
from collections import defaultdict
from decimal import ROUND_DOWN, Decimal, localcontext

from django.conf import settings
from django.db.models import Q
from ninja.errors import HttpError

from modules.hr import services as hr
from modules.organization.services import payroll_calendar_dates, payroll_calendar_evidence

from ..models import PayrollEntity, PayrollProfileVersion
from .bank_rounding import balance_bank_rounding
from .close_entity_weights import (
    TAX_TYPES,
    approved_payday,
    entity_weights,
    new_entity_cutoff,
    resolve_latest_profile_entity,
    unique_entity_ids_by_name,
)
from .salary_employment import employment_spans, period_hire_start

ZERO = Decimal(0)
CENT = Decimal(".01")
DEFAULT_SWITCH_POLICY = {"basis": "PAYROLL_PROFILE", "switch": "NEW_ENTITY"}


def portion(amount, weights):
    """最大余数法分到分；按稳定输入顺序分配同额尾差。负数保留符号。"""
    with localcontext(prec=58):
        n = Decimal(str(amount))
        total = sum(weights, ZERO)
        if total <= 0 or any(w < 0 for w in weights):
            raise HttpError(409, "分配分母无效")
        if n != n.quantize(CENT):
            raise HttpError(409, "待分配金额不是整分")
        exact = [abs(n) * w / total for w in weights]
        parts = [x.quantize(CENT, rounding=ROUND_DOWN) for x in exact]
        rem = int((abs(n) - sum(parts, ZERO)) / CENT)
        for i in sorted(range(len(weights)), key=lambda i: (parts[i] - exact[i], i))[:rem]:
            parts[i] += CENT
        return [v if n >= 0 else -v for v in parts]


def period_policy(month):
    cfg = getattr(settings, "PAYROLL_CLOSE_CONFIG", {})
    raw_entry = (
        cfg.get("periods", {}).get(month.strftime("%Y-%m"))
        if isinstance(cfg, dict) and isinstance(cfg.get("periods", {}), dict)
        else None
    )
    if raw_entry is not None and not isinstance(raw_entry, dict):
        raise HttpError(409, "未核准本月主体切点与经营成本口径")
    entry = dict(raw_entry) if isinstance(raw_entry, dict) else {}
    cost_basis = entry.get("cost_basis", "TAXABLE_PLUS_EMPLOYER")
    if cost_basis not in ("NET_PLUS_EMPLOYER", "TAXABLE_PLUS_EMPLOYER"):
        raise HttpError(409, "未核准本月主体切点与经营成本口径")
    if "source_ref" in entry and (
        not isinstance(entry["source_ref"], str) or not entry["source_ref"].strip()
    ):
        raise HttpError(409, "未核准本月主体切点与经营成本口径")
    return {
        **entry,
        "source_ref": entry.get("source_ref") or "default-latest-entity-2026-12-17",
        "cost_basis": cost_basis,
        # §6.4 发薪全月归于最新主体，旧分段配置仅可继续用于报税。
        "bank": dict(DEFAULT_SWITCH_POLICY),
        "tax": entry["tax"] if "tax" in entry else dict(DEFAULT_SWITCH_POLICY),
    }


def prepare_entity_context(month, persons, *, lock=False):
    cfg = period_policy(month)
    end = month.replace(day=calendar.monthrange(month.year, month.month)[1])
    last = end
    if any(
        isinstance(cfg.get(k), dict) and cfg[k].get("switch") == "PAY_DATE" for k in ("bank", "tax")
    ):
        last = approved_payday(cfg, end)
    versions = PayrollProfileVersion.objects.all()
    enabled = PayrollEntity.objects.filter(is_enabled=True).order_by("pk")
    if lock:
        from ..models import PayrollPersonProfile

        list(
            PayrollPersonProfile.objects.select_for_update()
            .filter(person_id__in=persons)
            .order_by("pk")
            .values_list("pk", flat=True)
        )
        versions = versions.select_for_update(of=("self",))
        enabled = enabled.select_for_update(of=("self",))
    by = defaultdict(list)
    for v in (
        versions.filter(
            profile__person_id__in=persons,
            effective_from__lte=last,
            status__in=("EFFECTIVE", "CONFLICT_PENDING"),
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=month))
        .select_related("profile")
        .order_by("effective_from", "sort_order", "pk")
    ):
        by[v.profile.person_id].append(v)
    working = payroll_calendar_evidence(month, end)[0]
    _, raw_paid_dates = payroll_calendar_dates(month, end)
    assigns = hr.payroll_period_assignments(list(persons), month, end) if persons else {}
    exits = hr.payroll_confirmed_exits(list(persons)) if persons else {}
    contracts = (
        hr.payroll_latest_contract_companies(
            list(persons), start=month, end=end, include_conflicts=True
        )
        if persons
        else {}
    )
    return (
        cfg,
        end,
        last,
        by,
        dict(enabled.values_list("pk", "name")),
        working,
        raw_paid_dates,
        assigns,
        exits,
        contracts,
    )


def _person_split_bounds(person, month, end, raw_paid_dates, assigns, exits):
    pa = assigns.get(person.pk, ())
    hire_start = period_hire_start(person, pa, month)
    if not raw_paid_dates:
        return hire_start, ()
    if pa:
        try:
            spans = employment_spans(pa, month, end, person, exits.get(person.pk))
        except ValueError:
            spans = ()
        ft_paid = {
            d
            for d in raw_paid_dates
            if any(s.kind == "FULL_TIME" and s.first <= d <= s.last for s in spans)
        }
        return hire_start, ft_paid
    if getattr(person, "employment_type", None) == "FULL_TIME":
        return hire_start, set(raw_paid_dates)
    return hire_start, ()


def allocations(row, person, month, context):
    if len(context) == 10:
        cfg, end, payday, versions, entities, working, raw_paid_dates, assigns, exits, contracts = (
            context
        )
    else:
        cfg, end, payday, versions, entities, working, raw_paid_dates, assigns, exits = context
        contracts = {}
    hire_start, ft_paid = _person_split_bounds(person, month, end, raw_paid_dates, assigns, exits)
    person_versions = versions.get(person.pk, ())
    exit_date = exits.get(person.pk)
    # PAY_DATE 可能把另一侧的查询延长到次月。NEW_ENTITY 只比较本期在职区间内的档案与主合同。
    cutoff = new_entity_cutoff(hire_start, end, exit_date)
    month_versions = [
        v
        for v in person_versions
        if v.effective_from <= cutoff and (not v.effective_to or v.effective_to >= hire_start)
    ]
    contract_entity_id = None
    contract = contracts.get(person.pk)
    if month_versions and contract and contract["starts_on"] <= cutoff:
        entity_id_by_name = unique_entity_ids_by_name(entities)
        contract_entity_id, _ = resolve_latest_profile_entity(
            month_versions[-1], contract, entity_id_by_name
        )
        bank = cfg.get("bank")
        if (
            contract_entity_id is None
            and isinstance(bank, dict)
            and bank.get("basis") == "PAYROLL_PROFILE"
            and bank.get("switch") == "NEW_ENTITY"
        ):
            raise HttpError(409, "最新主合同未匹配到唯一启用的发薪主体，请核对")
    out = {}
    for side in ("bank", "tax"):
        evidence = (
            {"approved_rate_days": row["approved_rate_days"]} if "approved_rate_days" in row else {}
        )
        side_policy = cfg.get(side)
        declared = row.get("filing_income_by_part") if side == "tax" else None
        if declared:
            if any(
                owner not in entities or amount < 0 for (owner, _), amount in declared.items()
            ) or sum(declared.values(), ZERO) != Decimal(row["columns"]["AU"]):
                raise HttpError(409, "申报主体或分项合计与本次工资不符，请重新核对")
            weights = declared if any(declared.values()) else dict.fromkeys(declared, Decimal(1))
        else:
            weights = entity_weights(
                side,
                side_policy,
                person_versions,
                person,
                month,
                end,
                payday,
                entities,
                working,
                row["columns"],
                paid_dates=ft_paid,
                hire_start=hire_start,
                exit_date=exit_date,
                contract_entity_id=(
                    contract_entity_id
                    if side == "bank"
                    or (not row.get("actual_tax_by_part") and not row.get("actual_tax_by_entity"))
                    else None
                ),
                **evidence,
            )
        keys = list(weights)
        cols = row["columns"]
        if (
            side == "tax"
            and not declared
            and isinstance(side_policy, dict)
            and side_policy.get("switch") == "NEW_ENTITY"
            and side_policy.get("basis") == "PAYROLL_PROFILE"
            and row.get("actual_tax_by_part")
        ):
            actual = row["actual_tax_by_part"]
            in_month_parts = {
                (v.payroll_entity_id, TAX_TYPES.get(v.tax_type))
                for v in month_versions
                if v.payroll_entity_id in entities and TAX_TYPES.get(v.tax_type)
            }
            if contract_entity_id is not None:
                latest_tax = TAX_TYPES.get(month_versions[-1].tax_type)
                if contract_entity_id in entities and latest_tax:
                    in_month_parts.add((contract_entity_id, latest_tax))
            if set(actual).issubset(in_month_parts) and sum(actual.values(), ZERO) == Decimal(
                cols["AV"]
            ):
                keys = sorted(actual)
                day_weights = defaultdict(Decimal)
                for v in month_versions:
                    part_key = (v.payroll_entity_id, TAX_TYPES.get(v.tax_type))
                    if part_key in actual and working:
                        left = max(hire_start, v.effective_from)
                        right = min(cutoff, v.effective_to or cutoff)
                        day_weights[part_key] += Decimal(sum(left <= dt <= right for dt in working))
                weights = {k: (day_weights[k] if day_weights[k] > 0 else Decimal(1)) for k in keys}
        if (
            side == "tax"
            and row.get("source_refs", {}).get("tax")
            and not row.get("actual_tax_by_part")
        ):
            raise HttpError(409, "当前税单缺少已核的主体和实际申报税类")
        factors = [weights[k] for k in keys]
        records = [
            {"entity_id": k[0], "entity_name": entities[k[0]], "tax_type": k[1], "columns": {}}
            for k in keys
        ]
        for code in ("AU", "AS", "AV", "AW", "AX", "AY", "AZ"):
            if declared and code == "AU":
                amounts = [declared[key] for key in keys]
            elif side == "tax" and code == "AV" and "actual_tax_by_part" in row:
                actual = row["actual_tax_by_part"]
                if set(actual) != set(keys) or sum(actual.values(), ZERO) != Decimal(cols["AV"]):
                    raise HttpError(409, "报税主体或税类与已核税单不一致，不能用合计税额代替分段")
                amounts = [actual[key] for key in keys]
            elif (
                side == "tax" and code == "AV" and (len(keys) > 1 or "actual_tax_by_entity" in row)
            ):
                actual = row.get("actual_tax_by_entity", {})
                ids = [key[0] for key in keys]
                if (
                    not actual
                    and row.get("source_refs", {}).get("tax_waiver")
                    and Decimal(cols["AV"]) == ZERO
                ):
                    amounts = [ZERO] * len(keys)
                elif (
                    len(set(ids)) != len(ids)
                    or set(actual) != set(ids)
                    or sum(actual.values(), ZERO) != Decimal(cols["AV"])
                ):
                    raise HttpError(
                        409, "分主体报税必须有齐全且与本次工资相符的实际税单，不按工作日估算个税"
                    )
                else:
                    amounts = [actual[eid] for eid in ids]
            else:
                amounts = portion(cols[code], factors)
            for dest, n in zip(records, amounts, strict=True):
                dest["columns"][code] = format(n, ".2f")
        if side == "bank":
            try:
                balance_bank_rounding(records, factors)
            except ValueError as err:
                raise HttpError(409, str(err)) from None
        for dest in records:
            c = dest["columns"]
            ba = sum((Decimal(c[k]) for k in ("AV", "AW", "AX", "AY", "AZ")), ZERO)
            bb = Decimal(c["AU"]) - Decimal(c["AS"]) - ba
            if side == "bank" and bb < 0:
                # BANK 行表示真实拆发；TAX 行只是分主体申报的收入和实际代扣，并非该主体的付款。
                raise HttpError(409, "分主体实发为负，须核对切分依据")
            c.update(
                BA=format(ba, ".2f"),
                BB=format(bb, ".2f"),
                F=dest["entity_name"],
                J=dest["tax_type"] or cols["J"],
            )
        out[side.upper()] = records
    return out
