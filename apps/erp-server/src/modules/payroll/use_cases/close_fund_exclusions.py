"""没有实缴记录不是零。仅接受财务按工资月和费款月逐人核准的非缴存名单。"""

from collections import defaultdict
from datetime import date, timedelta

from django.conf import settings
from django.db.models import Q
from ninja.errors import HttpError

from ..models import CoverageFundContribution, PayrollProfileVersion, PayrollStatutoryPosting
from .coverage_common import period_end
from .coverage_history import history
from .statutory_batches_config import current_config, month_start, month_text, positive
from .statutory_batches_read import reconciled_fund_payments


def verified_noncontributors(month, people):
    month = month_start(month)
    cfg = settings.PAYROLL_CLOSE_CONFIG.get("periods", {}).get(month_text(month), {})
    claim = cfg.get("fund_not_applicable") if isinstance(cfg, dict) else None
    if claim is None:
        return {}
    if not isinstance(claim, dict) or set(claim) != {"source_ref", "fee_month", "person_ids"}:
        raise HttpError(409, "公积金非缴存核准清单配置不完整")
    fee = month_start(claim["fee_month"])
    ids, ref = claim["person_ids"], claim["source_ref"]
    if (
        (fee.year - month.year) * 12 + fee.month - month.month not in (0, 1)
        or not isinstance(ref, str)
        or not ref.strip()
        or len(ref) > 128
        or not isinstance(ids, list)
        or len(ids) > 20000
        or not all(positive(i) for i in ids)
        or len(ids) != len(set(ids))
    ):
        raise HttpError(409, "公积金非缴存核准清单缺少有效依据")
    selected = set(ids).intersection(people)
    if not selected:
        return {}
    import_cfg = current_config(None, month, fee)
    if import_cfg.issues and settings.PAYROLL_STATUTORY_IMPORT_CONFIG:
        raise HttpError(409, "公积金归属配置不能核验，不能确认非缴存")
    mapped_fees_by_entity = {}
    other_salary_entities_by_fee = defaultdict(set)
    if not import_cfg.issues and not import_cfg.self_service:
        for entry in settings.PAYROLL_STATUTORY_IMPORT_CONFIG["periods"]:
            if entry["kind"] != "FUND":
                continue
            ent_id = entry["entity_id"]
            entry_fee = month_start(entry["fee_month"])
            if entry["salary_month"] == month_text(month):
                mapped_fees_by_entity[ent_id] = entry_fee
            else:
                other_salary_entities_by_fee[entry_fee].add(ent_id)
    end = period_end(month)
    candidate_fees = {month}
    if end < date.max:
        candidate_fees.add(end + timedelta(days=1))
    for entry_fee, ent_id in (
        PayrollStatutoryPosting.objects.filter(
            kind="FUND", fee_month__in=candidate_fees, batch__status="CONFIRMED"
        )
        .exclude(salary_month=month)
        .values_list("fee_month", "batch__entity_id")
    ):
        other_salary_entities_by_fee[entry_fee].add(ent_id)
    for entry_fee, ent_id in (
        CoverageFundContribution.objects.filter(
            fee_month__in=candidate_fees, row__file__batch__status="CONFIRMED"
        )
        .exclude(salary_month=month)
        .values_list("fee_month", "entity_id")
    ):
        other_salary_entities_by_fee[entry_fee].add(ent_id)
    conflicts = set(
        PayrollStatutoryPosting.objects.filter(
            Q(fee_month=fee) | Q(salary_month=month),
            person_id__in=selected,
            kind="FUND",
            batch__status="CONFIRMED",
        ).values_list("person_id", flat=True)
    )
    conflicts.update(
        CoverageFundContribution.objects.filter(
            Q(fee_month=fee) | Q(salary_month=month),
            person_id__in=selected,
            row__file__batch__status="CONFIRMED",
        ).values_list("person_id", flat=True)
    )
    _, incomplete = reconciled_fund_payments(month, selected)
    conflicts.update(incomplete)
    for pid, ent_id in (
        PayrollProfileVersion.objects.filter(
            profile__person_id__in=selected,
            effective_from__lte=end,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=month))
        .values_list("profile__person_id", "payroll_entity_id")
    ):
        if ent_id in mapped_fees_by_entity and mapped_fees_by_entity[ent_id] != fee:
            conflicts.add(pid)
    for cf in sorted(candidate_fees):
        for (ent_id, pid), row in history("FUND", cf, person_ids=selected).items():
            if not (row["active"] or row["backpay"]):
                continue
            if cf == fee or (
                ent_id not in other_salary_entities_by_fee[cf]
                and mapped_fees_by_entity.get(ent_id, cf) == cf
            ):
                conflicts.add(pid)
        cfg_cf = import_cfg if cf == fee else current_config(None, month, cf)
        for pid, ent_id in cfg_cf.fund_owners.items():
            if pid not in selected:
                continue
            if cf == fee or (
                ent_id not in other_salary_entities_by_fee[cf]
                and mapped_fees_by_entity.get(ent_id, cf) == cf
            ):
                conflicts.add(pid)
    return {
        pid: {"reference": ref, "fee_month": month_text(fee), "conflict": pid in conflicts}
        for pid in selected
    }
