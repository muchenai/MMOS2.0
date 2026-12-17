"""跨主体税单的分母：只读封口工资的扣款前列，与正式报税底表共用分段算法。"""

import calendar
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.hr import services as hr
from modules.organization.services import payroll_calendar_dates, payroll_calendar_evidence

from ..models import PayrollEntity, PayrollPersonIdentity
from .close_attribution import _person_split_bounds, portion
from .close_entity_weights import TAX_TYPES, configured_tax_split, entity_weights, version_entity
from .monthly_source_releases import source_read_scope
from .rate_evidence import month_versions
from .statutory_batches_config import digest, month_text, positive


@dataclass(frozen=True, repr=False)
class TaxBasis:
    monthly_wage: Decimal
    amounts: dict[tuple[int, str], Decimal]
    fingerprint: str

    def types_for(self, owner):
        return {tax_type for entity, tax_type in self.amounts if owner == entity}

    @property
    def owners(self):
        return {entity for entity, _ in self.amounts}

    @property
    def class_split(self):
        return len(self.owners) < len(self.amounts)


def part_set(policy, versions):
    parts = [(version_entity(policy, v), TAX_TYPES.get(v.tax_type)) for v in versions]
    return set(parts) if parts and all(positive(owner) and tax for owner, tax in parts) else set()


def owner_set(policy, versions):
    """空集表示归属不明，绝不能用末段或当前档案兜底。"""
    owners = [version_entity(policy, v) for v in versions]
    return set(owners) if owners and all(positive(owner) for owner in owners) else set()


@sensitive_variables()
def _income_rows(cycle, month, end, people):
    from .monthly_salary_trial import _build_trial_rows

    versions = month_versions(month, end)
    with source_read_scope():
        for offset in range(0, len(people), 500):
            yield from _build_trial_rows(
                cycle, versions, people[offset : offset + 500], month, end, with_deductions=False
            )


@sensitive_variables()
def build_plans(cycle, fee, cfg, people, *, by_person=None, enabled=None, identity_keys=None):
    """只为有多个已核主体的人返回计划。缺证或同一主体内税类不唯一时不返回。"""
    if not people or cfg.issues or not cfg.tax_periods:
        return {}
    month = cycle.month
    end = month.replace(day=calendar.monthrange(month.year, month.month)[1])
    policy = configured_tax_split(month_text(month))
    if not policy or policy.get("allocation") != "CONFIRMED_WORKDAY_WEIGHTS":
        return {}
    # 独立报税不依赖银行切点、经营成本或 AV。
    approval = settings.PAYROLL_CLOSE_CONFIG["periods"][month_text(month)].get("source_ref")
    if not isinstance(approval, str) or not approval.strip():
        return {}
    by_id = {p.pk: p for p in people}
    if by_person is None:
        by_person = defaultdict(list)
        for v in (
            month_versions(month, end)
            .filter(profile__person_id__in=by_id)
            .select_related("profile")
            .order_by("effective_from", "sort_order", "pk")
        ):
            by_person[v.profile.person_id].append(v)
    parts = {pid: part_set(policy, by_person.get(pid, ())) for pid in by_id}
    by_id = {
        pid: p
        for pid, p in by_id.items()
        if len(parts[pid]) > 1 and {e for e, _ in parts[pid]} <= cfg.tax_periods.keys()
    }
    if not by_id:
        return {}
    if enabled is None:
        enabled = set(PayrollEntity.objects.filter(is_enabled=True).values_list("pk", flat=True))
    if identity_keys is None:
        identity_keys = dict(
            PayrollPersonIdentity.objects.filter(person_id__in=by_id).values_list(
                "person_id", "id_number_digest"
            )
        )
    working, _ = payroll_calendar_evidence(month, end)
    if working is None:
        return {}
    _, raw_paid_dates = payroll_calendar_dates(month, end)
    assigns = hr.payroll_period_assignments(list(by_id), month, end)
    exits = hr.payroll_confirmed_exits(list(by_id))
    plans = {}
    for item in _income_rows(cycle, month, end, list(by_id.values())):
        pid, cols = item["person_id"], item["columns"]
        p, versions = by_id[pid], by_person[pid]
        if (
            cols.get("AU") is None
            or not identity_keys.get(pid)
            or item["employee_no"] != p.employee_no
            or item["name"] != p.name
            or not p.employee_no
        ):
            continue
        if any(
            v.payroll_entity_id not in enabled
            or v.payroll_entity_id not in cfg.tax_periods[version_entity(policy, v)].members
            for v in versions
        ):
            continue
        hire_start, ft_paid = _person_split_bounds(p, month, end, raw_paid_dates, assigns, exits)
        try:
            weights = entity_weights(
                "tax",
                policy,
                versions,
                p,
                month,
                end,
                end,
                enabled,
                working,
                cols,
                approved_rate_days=item.get("approved_rate_days"),
                paid_dates=ft_paid,
                hire_start=hire_start,
            )
            wage = Decimal(cols["AU"])
            amounts = portion(wage, list(weights.values()))
        except HttpError:
            continue
        # 未核准的零工作日段不冒认为整月；有核准零天数的段仍需其实际税单。
        if set(weights) != parts[pid]:
            continue
        wages = dict(zip(weights, amounts, strict=True))
        basis = [
            pid,
            identity_keys[pid],
            p.employee_no,
            p.name,
            str(p.hire_date),
            str(month),
            str(fee),
            cycle.pk,
            cycle.version,
            str(cycle.sealed_at),
            approval,
            policy["basis"],
            policy["allocation"],
            str(wage),
            cols["L"],
            cols["O"],
            sorted(str(d) for d in working),
            # 仅收入相关来源用于核定 AU；五险、公积金、已确认税款不能反过来影响其自身分母。
            {
                k: (item.get("performance_basis_ref") or v) if k == "performance" else v
                for k, v in item["source_refs"].items()
                if k
                in (
                    "attendance",
                    "adjustment",
                    "benefits",
                    "training",
                    "performance",
                    "rate_approval",
                )
            },
            [
                (
                    v.pk,
                    v.version_no,
                    v.payroll_entity_id,
                    version_entity(policy, v),
                    v.tax_type,
                    str(v.effective_from),
                    str(v.effective_to),
                )
                for v in versions
            ],
            [
                (e, tax, str(weights[e, tax]), str(wages[e, tax]), cfg.tax_periods[e].source_ref)
                for e, tax in wages
            ],
        ]
        plans[pid] = TaxBasis(wage, wages, digest("tax_segment_basis_v1", basis))
    return plans
