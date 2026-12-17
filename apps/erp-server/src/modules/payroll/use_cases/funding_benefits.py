"""备资读取工资期内可核对的见习与通勤资格。"""

from collections import defaultdict

from django.db.models import F

from modules.integration.models import FeishuPersonnelSourceSnapshot

from ..models import PayrollSubsidyPolicyConfig
from .salary_employment import employment_spans
from .subsidy_ledgers import MINOR_LANGUAGE_OFFLINE_POSITION, extract_snapshot_plain_text


def ready_flags(month, end, people, versions, assignments, exits):
    amounts = defaultdict(dict)
    policies = {
        p.policy_key: p
        for p in PayrollSubsidyPolicyConfig.objects.filter(
            policy_key__in=("INTERNSHIP_SUBSIDY", "COMMUTE_SUBSIDY")
        )
    }

    def active(policy):
        return (not policy.effective_from_month or policy.effective_from_month <= month) and (
            not policy.valid_until_month or policy.valid_until_month >= month
        )

    sources = dict(
        FeishuPersonnelSourceSnapshot.objects.filter(
            person_id__in=[p.pk for p in people],
            source="FEISHU_PERSONNEL_MASTER",
            state="AVAILABLE",
            employee_no_snapshot=F("person__employee_no"),
            last_success_at__date__range=(month, end),
        ).values_list("person_id", "snapshot__雇主责任险")
    )
    for person in people:
        pid = person.pk
        history = assignments.get(pid, ())
        try:
            spans = employment_spans(history, month, end, person, exits.get(pid))
        except ValueError:
            continue
        entry = amounts[pid]
        internship = policies.get("INTERNSHIP_SUBSIDY")
        if internship:
            if not active(internship) or not spans:
                entry["trainee_eligible"] = False
            elif sources.get(pid) is not None:
                entry["trainee_eligible"] = "见习人员" in extract_snapshot_plain_text(sources[pid])
                entry["trainee_standard"] = internship.monthly_amount
        commute = policies.get("COMMUTE_SUBSIDY")
        if not commute:
            continue
        kinds = {s.kind for s in spans}
        if not active(commute) or "INTERN" not in kinds:
            entry["commute_eligible"] = False
            continue
        if kinds != {"INTERN"} or spans[-1].last != end:
            continue
        vv = versions.get(pid, ())
        units = {v.p_unit for v in vv}
        if not vv or any(v.status != "EFFECTIVE" for v in vv) or len(units) != 1:
            continue
        # 若月中资格改变，须取本月发布的核定结论。
        refs = {(a["position_name_snapshot"], a["work_location_name_snapshot"]) for a in history}
        if len(refs) != 1:
            continue
        role, location = refs.pop()
        if units == {"MONTHLY"} or (role and role != MINOR_LANGUAGE_OFFLINE_POSITION):
            entry["commute_eligible"] = False
        elif role == MINOR_LANGUAGE_OFFLINE_POSITION and location:
            entry["commute_eligible"] = "线上" not in location
            entry["commute_standard"] = commute.monthly_amount
    return amounts
