"""按（报税主体，税类）认领实际税单。部分、错期或分母过期的记录不提供当前 AV。"""

from collections import defaultdict
from decimal import Decimal, localcontext

from django.db.models import F, Q
from django.views.decorators.debug import sensitive_variables

from ..models import (
    PayrollAttendanceCycle,
    PayrollStatutoryRow,
    PayrollTaxSegmentPosting,
)
from .close_entity_weights import configured_tax_split
from .rate_evidence import trial_people
from .split_tax_basis import build_plans
from .split_tax_sources import source_class
from .statutory_batches_config import current_config, digest, month_start, month_text
from .statutory_import import _allowed


def _claimed_sources(batch_ids, person_ids):
    sources = defaultdict(set)
    for bid, pid, fp, template in PayrollStatutoryRow.objects.filter(
        file__batch_id__in=batch_ids,
        person_id__in=person_ids,
        file__claimed=True,
        file__template__in=("TAX_A", "TAX_B1", "TAX_B2", "TAX_B3"),
        file__issue="",
        issue="",
        reported_tax__isnull=False,
    ).values_list("file__batch_id", "person_id", "file__fingerprint", "file__template"):
        sources[bid, pid].add((fp, template))
    return sources


def _current_segment(s, plan, cfg, sources):
    if (
        not plan
        or s.basis_digest != plan.fingerprint
        or s.monthly_wage != plan.monthly_wage
        or s.segment_wage != plan.amounts.get((s.entity_id, s.tax_type))
    ):
        return False
    if s.expected_entities != sorted(plan.owners) or s.expected_parts != _expected_parts(plan):
        return False
    period = cfg.tax_periods.get(s.entity_id)
    if not period or not sources:
        return False
    for fp, template in sources:
        if fp not in period.sources or not _allowed(template, s.entity_id, cfg.rules):
            return False
        declared = period.tax_types.get(fp)
        if template == "TAX_A" and not declared and len(plan.types_for(s.entity_id)) == 1:
            continue  # 本人该主体只有一种核准税类，A 以完整证件及姓名核实。
        if source_class(template, declared) != s.tax_type:
            return False
    return True


def _expected_parts(plan):
    return [list(k) for k in sorted(plan.amounts)] if plan.class_split else None


def occupied_segments(batch, people, evidence):
    claimed = list(
        PayrollTaxSegmentPosting.objects.filter(
            Q(fee_month=batch.fee_month) | Q(salary_month=batch.salary_month), person_id__in=people
        )
    )
    if not claimed:
        return set()
    candidates = {c.person_id: c.tax_type for c in evidence.roster} if evidence else {}
    sources = _claimed_sources({s.batch_id for s in claimed}, people)
    return {
        s.person_id
        for s in claimed
        if (s.entity_id, s.tax_type) == (batch.entity_id, candidates.get(s.person_id))
        or (s.salary_month, s.fee_month) != (batch.salary_month, batch.fee_month)
        or not evidence
        or not _current_segment(
            s,
            evidence.tax_plans.get(s.person_id),
            evidence.config,
            sources[s.batch_id, s.person_id],
        )
    }


def new_segment(batch, pid, plan, tax_type, amount):
    return PayrollTaxSegmentPosting(
        batch=batch,
        person_id=pid,
        entity_id=batch.entity_id,
        salary_month=batch.salary_month,
        fee_month=batch.fee_month,
        tax_type=tax_type,
        monthly_wage=plan.monthly_wage,
        segment_wage=plan.amounts[batch.entity_id, tax_type],
        personal=amount,
        expected_entities=sorted(plan.owners),
        expected_parts=_expected_parts(plan),
        basis_digest=plan.fingerprint,
    )


def _unavailable(ref, issue):
    return {
        "av": None,
        "by_entity": {},
        "by_part": {},
        "fee_month": None,
        "expected_au": None,
        "source_ref": ref,
        "issue": issue,
    }


def _confirmed(start):
    return PayrollTaxSegmentPosting.objects.filter(
        salary_month=start,
        batch__salary_month=start,
        batch__entity_id=F("entity_id"),
        batch__fee_month=F("fee_month"),
        batch__status="CONFIRMED",
    )


def confirmed_segment_people(month):
    """有真实分段扣款的人员范围，不等于已集齐全月 AV。"""
    return set(_confirmed(month_start(month)).values_list("person_id", flat=True).distinct())


@sensitive_variables()
def confirmed_tax_parts(month, person_ids):
    """仅内部消费。无分段的普通人不返回键；非当前有效且齐备的分段不返回金额。"""
    start, ids = month_start(month), set(person_ids)
    if not ids:
        return {}
    policy = configured_tax_split(month_text(start))
    out = {}
    postings = list(
        _confirmed(start)
        .filter(person_id__in=ids)
        .select_related("batch")
        .order_by("fee_month", "person_id", "entity_id", "tax_type")
    )
    if not postings:
        return out
    by_fee = defaultdict(lambda: defaultdict(list))
    for s in postings:
        by_fee[s.fee_month][s.person_id].append(s)
    sources = _claimed_sources({s.batch_id for s in postings}, ids)
    cycle = PayrollAttendanceCycle.objects.filter(
        month=start, status="SEALED", sealed_at__isnull=False
    ).first()
    for fee, groups in by_fee.items():
        cfg = current_config(None, start, fee)
        people = list(trial_people().filter(pk__in=groups)) if cycle and policy else []
        plans = build_plans(cycle, fee, cfg, people) if people else {}
        for pid, parts in groups.items():
            ref = "split-tax:" + digest(
                "tax_segment_receipts", [(s.pk, s.batch_id, s.batch.version) for s in parts]
            )
            plan = plans.get(pid)
            if not plan or not all(
                _current_segment(s, plan, cfg, sources[s.batch_id, pid]) for s in parts
            ):
                out[pid] = _unavailable(
                    ref, "已确认分段税单的工资、归属或来源依据已变化，原件保留，须重新核对。"
                )
            elif {(s.entity_id, s.tax_type) for s in parts} != plan.amounts.keys():
                out[pid] = _unavailable(
                    ref, "本月各报税主体、税类的申报单尚未全部确认，不合计个税。"
                )
            else:
                amounts = {(s.entity_id, s.tax_type): s.personal for s in parts}
                with localcontext(prec=38):
                    total = sum(amounts.values(), Decimal("0.00"))
                    by_entity = defaultdict(Decimal)
                    for (owner, _), n in amounts.items():
                        by_entity[owner] += n
                out[pid] = {
                    "av": total,
                    "by_entity": dict(by_entity),
                    "by_part": amounts,
                    "fee_month": month_text(fee),
                    "expected_au": plan.monthly_wage,
                    "source_ref": ref,
                    "issue": None,
                }
    return out
