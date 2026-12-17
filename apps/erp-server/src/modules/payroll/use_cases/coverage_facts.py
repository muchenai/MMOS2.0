"""只读投影：主库当前生效事实，不从打卡或项目名单推断资格。"""

from collections import defaultdict

from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.hr.models import (
    EmploymentAssignment,
    Person,
    PersonnelChange,
    Resignation,
)
from modules.hr.services import (
    effective_signed_main_contract_types,
    normalize_onboarding_employment_type,
)
from modules.integration.models import FeishuPersonnelSourceSnapshot

from ..models import (
    PayrollEntity,
    PayrollPersonIdentity,
    PayrollPersonProfile,
    PayrollProfileVersion,
)
from ..models.benefit_coverage import CoverageProfile, CoverageTask
from .coverage_common import batch_slot, signature
from .subsidy_ledgers import (
    extract_snapshot_plain_text,
    person_department_name,
    person_position_name,
    person_work_location_name,
)


def read_facts(day, *, person_ids=None, lock=False):
    people = Person.objects.filter(person_type="INTERNAL").select_related(
        "company", "organization", "position", "work_location_ref"
    )
    if person_ids is not None:
        people = people.filter(pk__in=person_ids)
    if lock:
        people = people.select_for_update(of=("self",))
    people = list(people.order_by("pk"))
    ids = [p.pk for p in people]
    current = (
        EmploymentAssignment.objects.filter(
            person_id__in=ids, is_primary=True, status="ACTIVE", effective_from__lte=day
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=day))
        .select_related("position", "work_location", "organization")
    )
    assignments = defaultdict(list)
    for a in current:
        assignments[a.person_id].append(a)
    masters = {
        s.person_id: s
        for s in FeishuPersonnelSourceSnapshot.objects.filter(
            person_id__in=ids, source="FEISHU_PERSONNEL_MASTER"
        ).only("person_id", "employee_no_snapshot", "state", "snapshot")
    }
    payroll = dict(
        PayrollPersonProfile.objects.filter(person_id__in=ids).values_list(
            "person_id", "payroll_entity_id"
        )
    )
    payroll_versions = defaultdict(list)
    for pid, entity, start, status in (
        PayrollProfileVersion.objects.filter(
            profile__person_id__in=ids,
            status__in=("EFFECTIVE", "CONFLICT_PENDING"),
            effective_from__lte=day,
        )
        .filter(Q(effective_to__gte=day) | Q(effective_to__isnull=True))
        .values_list("profile__person_id", "payroll_entity_id", "effective_from", "status")
    ):
        payroll_versions[pid].append((entity, start, status))
    exits = dict(
        Resignation.objects.filter(
            person_id__in=ids, change__status="APPLIED", last_working_date__lte=day
        )
        .order_by("person_id", "last_working_date")
        .values_list("person_id", "last_working_date")
    )
    change_dates = {}
    for pid, reason, stamp in (
        PersonnelChange.objects.filter(
            person_id__in=ids,
            status="APPLIED",
            effective_at__isnull=False,
            change_type__in=("WORK_LOCATION_CHANGE", "POSITION_TRANSFER", "RESIGNATION"),
        )
        .order_by("effective_at")
        .values_list("person_id", "change_type", "effective_at")
    ):
        event = timezone.localdate(stamp, timezone.get_fixed_timezone(480))
        if event <= day:
            change_dates[pid, reason] = event
    # 只按统一人员 ID 取签署事实；不能用「往届」或应签的模板冒充已经签约。
    former = {
        p.pk
        for p in people
        if normalize_onboarding_employment_type(p.employment_type) == "FORMER_INTERN"
        or any(
            normalize_onboarding_employment_type(a.employment_type) == "FORMER_INTERN"
            for a in assignments[p.pk]
        )
    }
    contracts = effective_signed_main_contract_types(former, as_of=day, lock=lock)
    tails = dict(
        PayrollPersonIdentity.objects.filter(person_id__in=ids).values_list(
            "person_id", "id_number_masked"
        )
    )
    facts = {}
    for p in people:
        arr = assignments[p.pk]
        a = arr[0] if len(arr) == 1 else None
        kind = normalize_onboarding_employment_type(a.employment_type if a else p.employment_type)
        s = masters.get(p.pk)
        master_ok = (
            s
            and s.state == "AVAILABLE"
            and s.employee_no_snapshot == p.employee_no
            and isinstance(s.snapshot, dict)
        )
        snap = s.snapshot if master_ok else {}
        pos, loc = person_position_name(p, a), person_work_location_name(p, a)
        versions = payroll_versions[p.pk]
        conflict = len(versions) > 1 or any(v[2] != "EFFECTIVE" for v in versions)
        entity = versions[0][0] if versions and not conflict else payroll.get(p.pk)
        event = max(
            (
                d
                for d in (
                    p.hire_date,
                    a.effective_from if a else None,
                    change_dates.get((p.pk, "WORK_LOCATION_CHANGE")),
                    change_dates.get((p.pk, "POSITION_TRANSFER")),
                )
                if d
            ),
            default=None,
        )
        loc_event = change_dates.get((p.pk, "WORK_LOCATION_CHANGE"))
        elig = "EXCLUDED"
        if p.employment_status == "LEFT":
            elig = "LEFT"
            event = exits.get(p.pk)
        elif p.employment_status in ("EMPLOYED", "LEAVING") and (
            p.hire_date is None or p.hire_date <= day
        ):
            if kind == "FULL_TIME":
                elig = "FULL_TIME"
            elif kind in ("STUDENT_INTERN", "FORMER_INTERN") or (
                p.employment_type or ""
            ).upper() in ("实习生", "INTERN", "INTERNSHIP"):
                if not master_ok or "雇主责任险" not in snap:
                    elig = "MASTER_UNVERIFIED"
                elif "见习人员" in extract_snapshot_plain_text(snap.get("雇主责任险")):
                    elig = "TRAINEE"
                elif kind == "FORMER_INTERN" and any("兼职" in c for c in contracts[p.pk]):
                    elig = "PART_TIME_AGREEMENT"
                elif kind == "FORMER_INTERN" and not any("实习" in c for c in contracts[p.pk]):
                    elig = "CONTRACT_UNVERIFIED"
                elif kind is None:
                    elig = "INTERN_TYPE_UNVERIFIED"
                elif not pos or not loc or loc in {"未知", "未填写", "待确认"}:
                    elig = "LOCATION_CONFLICT"
                elif "线上" in loc and loc_event and (not p.hire_date or loc_event >= p.hire_date):
                    # 已生效转线上是减员依据；若岗位仍写线下，仍需单列人事核正。
                    elig = "TRANSFER_ONLINE"
                elif ("线下" in pos) != ("线上" not in loc) or ("线上" in pos and "线下" in pos):
                    elig = "LOCATION_CONFLICT"
                elif "线下" in pos:
                    elig = "OFFLINE_INTERN"
                else:
                    elig = "ONLINE"
        else:
            elig = "PENDING" if p.employment_status == "PENDING_ONBOARDING" else "STATUS_UNVERIFIED"
        facts[p.pk] = {
            "person_id": p.pk,
            "employee_no": p.employee_no or "",
            "name": p.name,
            "work_no": extract_snapshot_plain_text(snap.get("工作号")),
            "document_tail": (tails.get(p.pk) or "")[-4:],
            "company_id": a.company_id if a and a.company_id else p.company_id,
            "company_name": extract_snapshot_plain_text(snap.get("合同归属"))
            or (p.company.organization_name if p.company_id else ""),
            "conversion_on": max(
                filter(
                    None,
                    (
                        a.effective_from if a else None,
                        change_dates.get((p.pk, "POSITION_TRANSFER")),
                    ),
                ),
                default=None,
            ),
            "location_on": loc_event,
            "payroll_entity_id": entity,
            "department": person_department_name(p, a),
            "position": pos,
            "location": loc,
            "employment_type": kind or p.employment_type,
            "employment_status": p.employment_status or "",
            "eligibility": elig,
            "event_on": event,
            "payroll_event_on": versions[0][1] if versions and not conflict else None,
            "assignment_conflict": len(arr) > 1 or conflict,
            "location_warning": elig == "TRANSFER_ONLINE" and "线下" in pos,
        }
    return facts


def desired(kind, fact, cfg, enabled):
    state = fact["eligibility"]
    if fact["assignment_conflict"]:
        return None, "ASSIGNMENT_CONFLICT"
    if state == "LEFT":
        return None, "STOP_LEFT"
    if kind == "LIABILITY" and state in ("FULL_TIME", "TRANSFER_ONLINE"):
        return None, "STOP_" + state
    if state.endswith("UNVERIFIED") or (kind == "LIABILITY" and state == "LOCATION_CONFLICT"):
        return None, state
    eligible = state == ("OFFLINE_INTERN" if kind == "LIABILITY" else "FULL_TIME")
    if (
        kind == "FUND"
        and fact["person_id"] in cfg.get("opt_in_person_ids", [])
        and fact["employment_status"] in ("EMPLOYED", "LEAVING")
    ):
        eligible = True
    if not eligible:
        return None, "EXCLUDED"
    links = cfg["source_entities"]
    owners = {
        links[k]
        for k in (f"company:{fact['company_id']}", f"payroll:{fact['payroll_entity_id']}")
        if k in links
    }
    if len(owners) != 1 or not owners <= enabled:
        return None, "ENTITY_UNVERIFIED"
    if not fact["event_on"] or not fact["employee_no"]:
        return None, "HR_FACT_UNVERIFIED"
    return owners.pop(), "ELIGIBLE"


def plan(kind, day, cfg, *, lock=False, person_ids=None):
    facts = read_facts(day, person_ids=person_ids, lock=lock)
    profiles = list(CoverageProfile.objects.filter(kind=kind, person_id__in=facts).order_by("pk"))
    by_person = defaultdict(list)
    for p in profiles:
        by_person[p.person_id].append(p)
    enabled = set(PayrollEntity.objects.filter(is_enabled=True).values_list("pk", flat=True))
    tasks = list(
        CoverageTask.objects.filter(
            profile__in=profiles, status__in=("PENDING", "SUBMITTED", "FAILED")
        ).order_by("pk")
    )
    opened = {t.profile_id: t for t in tasks}
    proposals, issues = [], []
    for pid, fact in facts.items():
        target, reason = desired(kind, fact, cfg, enabled)
        active = [p for p in by_person[pid] if p.state == "ACTIVE"]
        rows = []
        event = fact["event_on"]
        if fact["location_warning"] or (
            reason not in ("ELIGIBLE", "EXCLUDED") and not reason.startswith("STOP_")
        ):
            issues.append(
                {
                    "person_id": pid,
                    "code": "LOCATION_CONFLICT" if fact["location_warning"] else reason,
                }
            )
        for p in active:
            if reason.startswith("STOP_") or (target and target != p.entity_id):
                source = reason if not target else "ENTITY_TRANSFER"
                event = (
                    max(filter(None, (event, fact["payroll_event_on"])), default=None)
                    if target
                    else event
                )
                if reason == "STOP_FULL_TIME":
                    event = fact["conversion_on"]
                elif reason == "STOP_TRANSFER_ONLINE":
                    event = fact["location_on"]
                if event:
                    rows.append((p.entity_id, "STOP", source, p))
                else:
                    issues.append({"person_id": pid, "code": "EXIT_DATE_UNVERIFIED"})
        if target and all(p.entity_id != target for p in active):
            existing = next((p for p in by_person[pid] if p.entity_id == target), None)
            if active:
                event = max(filter(None, (event, fact["payroll_event_on"])), default=None)
            # 已手工停保、暂缓的人员不能因每日扫描被重复增员；须有新生效事实或经办人补缴。
            if (
                not existing
                or existing.state == "NONE"
                or (
                    existing.state == "STOPPED"
                    and event
                    and existing.effective_on
                    and event > existing.effective_on
                )
            ):
                rows.append(
                    (target, "ADD", "ENTITY_TRANSFER" if active else "HR_EFFECTIVE", existing)
                )
        for entity, action, source, profile in rows:
            batch, round_ = batch_slot(kind, event)
            key = signature([kind, pid, entity, action, source, event])
            outstanding = opened.get(profile.pk) if profile else None
            proposals.append(
                {
                    "person_id": pid,
                    "entity_id": entity,
                    "action": action,
                    "event_on": event,
                    "batch_month": batch,
                    "round": round_,
                    "source": source,
                    "source_key": key,
                    "pending_id": outstanding.pk if outstanding else None,
                }
            )
    return proposals, issues, facts


def require_plan_digest(old, new):
    if new != old:
        raise HttpError(409, "主库、配置或待办已经变化，请重新预检")
