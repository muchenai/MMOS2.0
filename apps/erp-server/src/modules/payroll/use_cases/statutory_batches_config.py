"""财务核定的版本化归属和来源清单。缺配置不妨碍结构预检，但绝不授权确认。"""

import json
import re
from dataclasses import dataclass, field, replace
from datetime import date

from django.conf import settings
from django.utils.crypto import salted_hmac
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from .close_entity_weights import TAX_TYPES, configured_tax_split
from .split_tax_sources import B_CLASSES
from .statutory_import import MAX_CANDIDATES, StatutoryRules

MONTH = re.compile(r"[1-9][0-9]{3}-(?:0[1-9]|1[0-2])")
SHA256 = re.compile(r"[a-f0-9]{64}")
DEFAULT_ACTIVE_FUND_STATUSES = frozenset({"正常", "正常缴存", "在缴"})


def shift_months(start: date, months: int) -> date:
    total = start.year * 12 + (start.month - 1) + months
    return date(total // 12, total % 12 + 1, 1)


def month_start(value):
    if type(value) is date and value.day == 1:
        return value
    if isinstance(value, str) and MONTH.fullmatch(value):
        return date.fromisoformat(value + "-01")
    raise HttpError(422, "月份必须为 YYYY-MM 或月首日期")


def month_text(value):
    return value.isoformat()[:7]


@sensitive_variables()
def digest(purpose, value):
    data = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return salted_hmac("payroll.statutory." + purpose, data, algorithm="sha256").hexdigest()


def positive(value):
    return type(value) is int and 0 < value < 2**63


def non_negative(value):
    return type(value) is int and 0 <= value < 2**63


def _tax_replaces(raw, sources):
    if not isinstance(raw, dict) or set(raw) - sources:
        raise ValueError
    out = {}
    for new, old in raw.items():
        if not isinstance(old, str) or not SHA256.fullmatch(old) or old == new:
            raise ValueError
        out[new] = old
    for start in out:
        cursor = out[start]
        seen = {start}
        while cursor in out:
            if cursor in seen:
                raise ValueError
            seen.add(cursor)
            cursor = out[cursor]
    return out


def _items(value, valid):
    if (
        not isinstance(value, list)
        or not all(valid(v) for v in value)
        or len(set(value)) != len(value)
    ):
        raise ValueError
    return frozenset(value)


def _label(value):
    return isinstance(value, str) and 0 < len(value.strip()) <= 128


@dataclass(frozen=True, repr=False)
class Period:
    sources: frozenset[str]
    members: frozenset[int]  # TAX：核定发薪主体；FUND：当期独立缴存档案中的人。
    source_ref: str = ""
    tax_types: dict[str, str] = field(default_factory=dict)
    tax_replaces: dict[str, str] = field(default_factory=dict)
    allow_any_source: bool = False


@dataclass(frozen=True, repr=False)
class ImportConfig:
    fingerprint: str
    issues: tuple[str, ...] = ()
    rules: StatutoryRules = field(default_factory=StatutoryRules)
    periods: dict[str, Period] = field(default_factory=dict)
    fund_owners: dict[int, int] = field(default_factory=dict)
    tax_periods: dict[int, Period] = field(default_factory=dict)  # 同一对工资月与费款月的主体清单。
    self_service: bool = False
    fee_month_offset: int = 0
    enabled_entity_ids: frozenset[int] = field(default_factory=frozenset)


def _self_service_rules(raw_rules, entity_rows):
    if raw_rules is not None:
        return StatutoryRules(
            weiming_entity_id=raw_rules.get("weiming_entity_id"),
            chengdu_entity_id=raw_rules.get("chengdu_entity_id"),
            chongqing_entity_ids=_items(raw_rules.get("chongqing_entity_ids", []), positive),
            chongqing_active_statuses=(
                _items(raw_rules["chongqing_active_statuses"], _label)
                if "chongqing_active_statuses" in raw_rules
                else DEFAULT_ACTIVE_FUND_STATUSES
            ),
            chengdu_active_statuses=(
                _items(raw_rules["chengdu_active_statuses"], _label)
                if "chengdu_active_statuses" in raw_rules
                else DEFAULT_ACTIVE_FUND_STATUSES
            ),
        )
    weiming_ids = [
        pk
        for pk, code, name, _ in entity_rows
        if "未明" in (name or "") or "weiming" in (code or "").lower()
    ]
    chengdu_ids = [
        pk
        for pk, code, name, region in entity_rows
        if pk not in weiming_ids
        and (
            "成都" in (name or "") or "成都" in (region or "") or "chengdu" in (code or "").lower()
        )
    ]
    weiming_id = weiming_ids[0] if len(weiming_ids) == 1 else None
    chengdu_id = chengdu_ids[0] if len(chengdu_ids) == 1 else None
    chongqing_ids = frozenset(
        pk for pk, _, _, _ in entity_rows if pk != weiming_id and pk != chengdu_id
    )
    return StatutoryRules(
        weiming_entity_id=weiming_id,
        chengdu_entity_id=chengdu_id,
        chongqing_entity_ids=chongqing_ids,
        chongqing_active_statuses=DEFAULT_ACTIVE_FUND_STATUSES,
        chengdu_active_statuses=DEFAULT_ACTIVE_FUND_STATUSES,
        allow_any_entity_template=True,
    )


def _self_service_config(raw, entity_id, salary_month, fee_month):
    from ..models import PayrollAttendanceCycle, PayrollEntity
    from ..models.benefit_coverage import CoverageProfile

    offset = raw.get(
        "fee_month_offset",
        getattr(settings, "PAYROLL_DEDUCTION_MONTH_OFFSET", 0),
    )
    if type(offset) is not int or offset not in (0, 1):
        return ImportConfig("", ("import_configuration_invalid",))
    salary, fee = month_start(salary_month), month_start(fee_month)
    entity_rows = list(
        PayrollEntity.objects.filter(is_enabled=True)
        .order_by("pk")
        .values_list("pk", "code", "name", "region_note")
    )
    enabled_ids = frozenset(pk for pk, _, _, _ in entity_rows)
    try:
        rules = _self_service_rules(raw.get("rules"), entity_rows)
    except (AttributeError, KeyError, TypeError, ValueError):
        return ImportConfig("", ("import_configuration_invalid",))
    delta = (fee.year - salary.year) * 12 + (fee.month - salary.month)
    selected, tax_periods = {}, {}
    source_ref = str(raw.get("version") or f"self-service-offset-{offset}")
    if delta == offset:
        for owner_id in enabled_ids:
            tax_periods[owner_id] = Period(
                frozenset(),
                frozenset({owner_id}),
                source_ref,
                allow_any_source=True,
            )
        if positive(entity_id) and entity_id in enabled_ids:
            selected["TAX"] = tax_periods[entity_id]
            sealed_people = set(
                PayrollAttendanceCycle.objects.filter(
                    month=salary, status="SEALED", sealed_at__isnull=False
                ).values_list("fusion_rows__person_id", flat=True)
            )
            sealed_people.discard(None)
            profile_people = set(
                CoverageProfile.objects.filter(kind="FUND", entity_id=entity_id).values_list(
                    "person_id", flat=True
                )
            )
            fund_members = frozenset(p for p in (sealed_people | profile_people) if positive(p))
            if len(fund_members) <= MAX_CANDIDATES:
                selected["FUND"] = Period(
                    frozenset(),
                    fund_members,
                    source_ref,
                    allow_any_source=True,
                )
    fp = digest(
        "self_service_config",
        [
            raw,
            offset,
            sorted(enabled_ids),
            rules.weiming_entity_id,
            rules.chengdu_entity_id,
            sorted(rules.chongqing_entity_ids),
        ],
    )
    return ImportConfig(
        fp,
        rules=rules,
        periods=selected,
        tax_periods=tax_periods,
        self_service=True,
        fee_month_offset=offset,
        enabled_entity_ids=enabled_ids,
    )


@sensitive_variables()
def current_config(entity_id, salary_month, fee_month):
    raw = getattr(settings, "PAYROLL_STATUTORY_IMPORT_CONFIG", {})
    if not isinstance(raw, dict):
        return ImportConfig("", ("import_configuration_invalid",))
    if "periods" not in raw:
        return _self_service_config(raw, entity_id, salary_month, fee_month)
    try:
        if not _label(raw.get("version")):
            raise ValueError
        r = raw["rules"]
        rules = StatutoryRules(
            weiming_entity_id=r.get("weiming_entity_id"),
            chengdu_entity_id=r.get("chengdu_entity_id"),
            chongqing_entity_ids=_items(r.get("chongqing_entity_ids", []), positive),
            chongqing_active_statuses=_items(r.get("chongqing_active_statuses", []), _label),
            chengdu_active_statuses=_items(r.get("chengdu_active_statuses", []), _label),
        )
        selected, fund_owners, tax_periods = {}, {}, {}
        source_owners, fee_owners, salary_owners, scope_fees = set(), set(), set(), {}
        if not isinstance(raw["periods"], list):
            raise ValueError
        for entry in raw["periods"]:
            kind, owner = entry["kind"], entry["entity_id"]
            salary, fee = entry["salary_month"], entry["fee_month"]
            if (
                kind not in {"TAX", "FUND"}
                or not positive(owner)
                or not MONTH.fullmatch(salary)
                or not MONTH.fullmatch(fee)
                or not _label(entry.get("source_ref"))
                or (kind, owner, salary) in salary_owners
                or (kind, owner, fee) in fee_owners
            ):
                raise ValueError
            # §6.3 的 M 是工资归属月。实际费款月只能为 M 或 M+1，仍须财务显式核定。
            delta = (int(fee[:4]) - int(salary[:4])) * 12 + int(fee[-2:]) - int(salary[-2:])
            if delta not in (0, 1):
                raise ValueError
            salary_owners.add((kind, owner, salary))
            fee_owners.add((kind, owner, fee))
            members = _items(
                entry.get("payroll_entity_ids" if kind == "TAX" else "person_ids", []), positive
            )
            sources = _items(
                entry.get("source_sha256", []), lambda s: isinstance(s, str) and SHA256.fullmatch(s)
            )
            types = entry.get("fund_types", {})
            if (
                not isinstance(types, dict)
                or set(types) - sources
                or any(v not in ("NORMAL", "BACKPAY") for v in types.values())
                or (kind != "FUND" and types)
            ):
                raise ValueError
            scope = {(kind, salary if kind == "TAX" else fee, member) for member in members}
            overlap = scope & scope_fees.keys()
            if (
                len(members) > MAX_CANDIDATES
                or sources & source_owners
                or (
                    overlap
                    and (
                        kind != "TAX"
                        or not configured_tax_split(salary)
                        or any(scope_fees[k] != fee for k in overlap)
                    )
                )
            ):
                # 原件全局排他。同一发薪主体只有在已核拆税且费款月相同时才可分属两个报税主体。
                raise ValueError
            scope_fees.update(dict.fromkeys(scope, fee))
            tax_types = entry.get("tax_types", {})
            if (
                not isinstance(tax_types, dict)
                or (tax_types and kind != "TAX")
                or set(tax_types) - sources
                or any(type(t) is not str or t not in TAX_TYPES for t in tax_types.values())
            ):
                raise ValueError
            tax_replaces = entry.get("tax_replaces", {})
            if tax_replaces and kind != "TAX":
                raise ValueError
            period = Period(
                sources,
                members,
                entry["source_ref"],
                {fp: TAX_TYPES[t] for fp, t in tax_types.items()},
                _tax_replaces(tax_replaces, sources) if kind == "TAX" else {},
            )
            if kind == "TAX" and (salary, fee) == (month_text(salary_month), month_text(fee_month)):
                tax_periods[owner] = period
            if kind == "FUND" and fee == month_text(fee_month):
                fund_owners.update(dict.fromkeys(members, owner))
            source_owners.update(sources)
            if (owner, salary, fee) == (entity_id, month_text(salary_month), month_text(fee_month)):
                selected[kind] = period
                if kind == "TAX":
                    rules = replace(rules, tax_types=period.tax_types)
                if kind == "FUND":
                    rules = replace(
                        rules,
                        fund_types=types,
                        fund_default_type="NORMAL" if members and "fund_types" not in entry else "",
                    )
        return ImportConfig(
            digest("config", raw),
            rules=rules,
            periods=selected,
            fund_owners=fund_owners,
            tax_periods=tax_periods,
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        return ImportConfig("", ("import_configuration_invalid",))


def file_issues(config, template, fingerprint, *, is_correction=False, fund_type=None):
    if not template:
        return ()
    kind = "FUND" if template.startswith("FUND_") else "TAX"
    period = config.periods.get(kind)
    if period is None:
        return ("fee_month_mapping_unconfirmed",)
    issues = []
    if not period.members:
        issues.append("fund_roster_unconfirmed" if kind == "FUND" else "tax_scope_unconfirmed")
    effective_fund_type = (
        fund_type
        if period.allow_any_source and fund_type in ("NORMAL", "BACKPAY")
        else config.rules.fund_types.get(fingerprint, config.rules.fund_default_type)
    )
    if kind == "FUND" and effective_fund_type not in ("NORMAL", "BACKPAY"):
        issues.append("fund_type_unconfirmed")
    if (
        kind == "TAX"
        and fingerprint in period.tax_types
        and template in B_CLASSES
        and period.tax_types[fingerprint] != B_CLASSES[template]
    ):
        issues.append("tax_type_mismatch")
    if not period.allow_any_source:
        if fingerprint not in period.sources:
            issues.append("source_attribution_unconfirmed")
        elif is_correction and kind == "TAX" and fingerprint not in period.tax_replaces:
            issues.append("correction_replacement_unconfirmed")
    return tuple(issues)
