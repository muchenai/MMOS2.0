"""财务确认普通整月税单时的个人身份、主体和税类依据。"""

import calendar
from dataclasses import dataclass

from ninja.errors import HttpError

from modules.hr import services as hr

from .close_entity_weights import BASES, TAX_TYPES, version_entity, whole_tax_versions
from .salary_employment import period_hire_start
from .statutory_batches_config import digest


@dataclass(frozen=True, repr=False)
class WholeTaxBasis:
    tax_type: str
    document_digest: str
    fingerprint: str


def whole_tax_scope(
    period,
    versions,
    person,
    month,
    anchor,
    owner,
    members,
    enabled,
    *,
    contract_entity_id=None,
):
    """核准切点取当日版本；未显式指定拆税时，支持月中换主体跨主体实际申报个税汇总。"""
    end = month.replace(day=calendar.monthrange(month.year, month.month)[1])
    hire_start = max(month, person.hire_date or month)
    if versions and versions[0].effective_from > hire_start:
        pa = hr.payroll_period_assignments([person.pk], month, end).get(person.pk, ())
        hire_start = period_hire_start(person, pa, month)
    policy = period.get("tax") if isinstance(period, dict) else None
    effective_anchor = anchor
    if (
        policy is None
        or (
            isinstance(policy, dict)
            and policy.get("switch") in ("NEW_ENTITY", "MONTH_END", "PAY_DATE")
        )
    ) and (
        versions and versions[-1].effective_to and hire_start <= versions[-1].effective_to < anchor
    ):
        exit_date = hr.payroll_confirmed_exits([person.pk]).get(person.pk)
        if exit_date and hire_start <= exit_date < anchor:
            effective_anchor = min(anchor, exit_date)
    try:
        selected = whole_tax_versions(versions, hire_start, effective_anchor)
    except HttpError:
        return None
    approval = None
    contract_switches_to_owner = bool(
        contract_entity_id is not None
        and contract_entity_id == owner
        and owner in members
        and owner in enabled
    )
    if policy is None:
        if contract_switches_to_owner:
            relevant = selected[-1:]
        else:
            distinct_entities = {v.payroll_entity_id for v in selected}
            if len(distinct_entities) > 1:
                relevant = [v for v in selected if v.payroll_entity_id == owner]
                if not relevant:
                    return selected[-1].payroll_entity_id, None, None
                if len({v.tax_type for v in relevant}) != 1:
                    return None
            else:
                if len({(v.payroll_entity_id, v.tax_type) for v in selected}) != 1:
                    return None
                relevant = selected
    else:
        if not isinstance(policy, dict) or policy.get("basis") not in BASES:
            return None
        approval = period.get("source_ref")
        if not isinstance(approval, str) or not approval.strip():
            return None
        if policy.get("switch") == "EFFECTIVE_DATE_SPLIT":
            relevant = selected
            if len({v.tax_type for v in relevant}) != 1:
                return None
        elif (
            policy.get("switch") == "NEW_ENTITY"
            and policy.get("basis") == "PAYROLL_PROFILE"
            and contract_switches_to_owner
        ):
            relevant = selected[-1:]
        elif (
            policy.get("switch") == "NEW_ENTITY"
            and len({version_entity(policy, v) for v in selected}) > 1
        ):
            relevant = [v for v in selected if version_entity(policy, v) == owner]
            if not relevant:
                fallback_owner = version_entity(policy, selected[-1])
                return (fallback_owner, None, None) if type(fallback_owner) is int else None
            if len({v.tax_type for v in relevant}) != 1:
                return None
        elif policy.get("switch") in ("NEW_ENTITY", "MONTH_END", "PAY_DATE"):
            relevant = selected[-1:]
        else:
            return None
        if not (
            policy.get("switch") == "NEW_ENTITY"
            and policy.get("basis") == "PAYROLL_PROFILE"
            and contract_switches_to_owner
        ):
            owners = [version_entity(policy, v) for v in relevant]
            if any(type(e) is not int or e <= 0 for e in owners) or len(set(owners)) != 1:
                return None
            if owners[0] != owner:
                return owners[0], None, None  # 已明确属于另一主体，不占用本主体的同名候选。
    if owner not in enabled or (
        not contract_switches_to_owner
        and any(
            v.payroll_entity_id not in members or v.payroll_entity_id not in enabled
            for v in relevant
        )
    ):
        return None
    tax = TAX_TYPES.get(relevant[-1].tax_type)
    if not tax:
        return None
    return (
        owner,
        tax,
        [
            approval,
            [policy.get(k) for k in ("switch", "basis", "allocation")] if policy else None,
            str(effective_anchor),
            [
                (
                    v.pk,
                    v.version_no,
                    v.payroll_entity_id,
                    v.tax_type,
                    str(max(hire_start, v.effective_from)),
                    str(min(effective_anchor, v.effective_to or effective_anchor)),
                )
                for v in selected
            ],
        ],
    )


def freeze_basis(scope, cycle, candidate, document_digest, fee, period):
    return WholeTaxBasis(
        candidate.tax_type,
        document_digest,
        digest(
            "whole_tax_basis_v1",
            [
                candidate.person_id,
                candidate.employee_no,
                candidate.name,
                document_digest,
                cycle.pk,
                cycle.version,
                str(cycle.sealed_at),
                str(cycle.month),
                str(fee),
                candidate.tax_entity_id,
                candidate.tax_type,
                period.source_ref,
                scope,
            ],
        ),
    )
