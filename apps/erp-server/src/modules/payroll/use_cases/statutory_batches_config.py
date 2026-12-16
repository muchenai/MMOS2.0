"""财务核定的版本化归属和来源清单。缺配置不妨碍结构预检，但绝不授权确认。"""

import json
import re
from dataclasses import dataclass, field
from datetime import date

from django.conf import settings
from django.utils.crypto import salted_hmac
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from .statutory_import import MAX_CANDIDATES, StatutoryRules

MONTH = re.compile(r"[1-9][0-9]{3}-(?:0[1-9]|1[0-2])")
SHA256 = re.compile(r"[a-f0-9]{64}")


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


@dataclass(frozen=True, repr=False)
class ImportConfig:
    fingerprint: str
    issues: tuple[str, ...] = ()
    rules: StatutoryRules = field(default_factory=StatutoryRules)
    periods: dict[str, Period] = field(default_factory=dict)


@sensitive_variables()
def current_config(entity_id, salary_month, fee_month):
    raw = getattr(settings, "PAYROLL_STATUTORY_IMPORT_CONFIG", {})
    if not raw:
        return ImportConfig("", ("import_configuration_missing",))
    try:
        if not isinstance(raw, dict) or not _label(raw.get("version")):
            raise ValueError
        r = raw["rules"]
        rules = StatutoryRules(
            weiming_entity_id=r.get("weiming_entity_id"),
            chengdu_entity_id=r.get("chengdu_entity_id"),
            chongqing_entity_ids=_items(r.get("chongqing_entity_ids", []), positive),
            chongqing_active_statuses=_items(r.get("chongqing_active_statuses", []), _label),
            chengdu_active_statuses=_items(r.get("chengdu_active_statuses", []), _label),
        )
        selected = {}
        source_owners, fee_owners, salary_owners, scope_owners = set(), set(), set(), set()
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
            scope = {(kind, salary if kind == "TAX" else fee, member) for member in members}
            if len(members) > MAX_CANDIDATES or scope & scope_owners or sources & source_owners:
                # 未实现月中拆分；相同来源或同一归属不能被两份清单相互矛盾地认领。
                raise ValueError
            scope_owners.update(scope)
            source_owners.update(sources)
            if (owner, salary, fee) == (entity_id, month_text(salary_month), month_text(fee_month)):
                selected[kind] = Period(sources, members)
        return ImportConfig(digest("config", raw), rules=rules, periods=selected)
    except (AttributeError, KeyError, TypeError, ValueError):
        return ImportConfig("", ("import_configuration_invalid",))


def file_issues(config, template, fingerprint):
    if not template:
        return ()
    kind = "FUND" if template.startswith("FUND_") else "TAX"
    period = config.periods.get(kind)
    if period is None:
        return ("fee_month_mapping_unconfirmed",)
    issues = []
    if not period.members:
        issues.append("fund_roster_unconfirmed" if kind == "FUND" else "tax_scope_unconfirmed")
    if fingerprint not in period.sources:
        issues.append("source_attribution_unconfirmed")
    return tuple(issues)
