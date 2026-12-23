"""薪资只读身份投影。只读取已核对的人员关系与当前卡；不回填 HR/不按姓名匹配。"""

import hashlib
import hmac
from collections import defaultdict
from datetime import date

from django.db.models import F, Q
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from ..models import (
    CandidateNumberReservation,
    EmploymentAssignment,
    EmploymentContract,
    OnboardingMaterialReceipt,
    PendingOnboarding,
    Person,
    PersonBankAccount,
    PersonnelChange,
)
from .contract_exit import _signed, is_main_contract
from .person_bank_accounts import (
    _canonical,
    _full_card_number,
    _keys,
    _unprotect,
    bank_summary_text,
)
from .person_contact_identity import resolve_people_contact_identities
from .person_dossier import _verified_intake, _verified_intakes


def _day(v):
    try:
        return date.fromisoformat(v) if isinstance(v, str) else None
    except ValueError:
        return None


@sensitive_variables()
def payroll_closing_people(person_ids, *, as_of, lock=False):
    """仅受权薪资服务内部使用；锁与发薪卡切换共享人员→银行记录的顺序。"""
    ids = set(person_ids)

    def locked(qs):
        return qs.select_for_update(of=("self",)) if lock else qs

    people = list(
        locked(Person.objects.filter(pk__in=ids))
        .select_related("work_location_ref", "organization", "position")
        .order_by("pk")
    )
    cards = {
        row.person_id: row
        for row in locked(
            PersonBankAccount.objects.filter(
                person_id__in=ids, is_payroll_card=True, state=PersonBankAccount.State.VERIFIED
            )
        ).order_by("person_id", "pk")
    }
    contracts = locked(
        EmploymentContract.objects.filter(status="ACTIVE").filter(
            Q(details__person_id__in=list(ids))
            | Q(details__person_id__in=[str(i) for i in ids])
            | Q(details__personId__in=list(ids))
            | Q(details__personId__in=[str(i) for i in ids])
        )
    ).order_by("pk")
    from .historical_contracts import _ledger_facts

    starts = {}
    exits = {}
    for c in contracts:
        raw_details = c.details if isinstance(c.details, dict) else {}
        if raw_details.get("ledger_deleted") is True:
            continue
        d = _ledger_facts(c) if isinstance(c.details, dict) else {}
        terms = d.get("terms") or {}
        if not _signed(c) or is_main_contract(d) is not True or not isinstance(terms, dict):
            continue
        try:
            pid = int(d.get("person_id", d.get("personId")))
        except (TypeError, ValueError):
            continue
        if pid not in ids:
            continue
        start = _day(terms.get("starts_on"))
        end = _day(terms.get("ends_on"))
        stop = _day(terms.get("termination_effective_on"))
        replace = _day(terms.get("replacement_effective_on"))
        if (
            start
            and start <= as_of
            and (not end or end >= as_of)
            and (not stop or stop > as_of)
            and (not replace or replace > as_of)
        ):
            starts.setdefault(pid, set()).add(start)
        if stop and (d.get("exit_link") or {}).get("state") == "applied":
            exits[pid] = max(stop, exits.get(pid, stop))
    for pid, stamp in PersonnelChange.objects.filter(
        person_id__in=ids,
        change_type="RESIGNATION",
        status="APPLIED",
        applied_at__isnull=False,
        effective_at__isnull=False,
    ).values_list("person_id", "effective_at"):
        from zoneinfo import ZoneInfo

        day = stamp.astimezone(ZoneInfo("Asia/Shanghai")).date()
        exits[pid] = max(day, exits.get(pid, day))
    intakes_by_person = _verified_intakes(ids)
    contacts_by_person = resolve_people_contact_identities(ids)
    out = {}
    for p in people:
        row = cards.get(p.pk)
        number = ""
        if row:
            try:
                number = _canonical(
                    _unprotect(row.account_number_ciphertext, row.account_number_key_version)
                )
                lookup = _keys()[2]
                if (
                    not _full_card_number(number)
                    or not hmac.compare_digest(
                        hmac.new(lookup, number.encode(), hashlib.sha256).hexdigest(),
                        row.account_number_digest,
                    )
                    or number[-4:] != row.account_number_last4
                ):
                    number = ""
            except Exception:
                # 加密、字符解码、配置等异常均不可把原字段输出到日志。
                raise HttpError(503, "发薪卡密文或密钥无法验证") from None
        intake = intakes_by_person.get(p.pk)
        phone = contacts_by_person.get(p.pk, {}).get("mobile", "")
        dates = starts.get(p.pk, set())
        out[p.pk] = {
            "employee_no": p.employee_no or "",
            "name": p.name,
            "department": p.organization.organization_name if p.organization_id else None,
            "position": p.position.position_name if p.position_id else None,
            "employment_status": p.employment_status,
            "work_location": p.work_location_ref.name
            if p.work_location_ref_id
            else (p.work_location or ""),
            "recruitment_number": intake.recruitment_number if intake else None,
            "contract_start": next(iter(dates)).isoformat() if len(dates) == 1 else None,
            "exit_date": exits.get(p.pk),
            "account_id": row.pk if row and number else None,
            "bank_number": number,
            "bank_name": bank_summary_text(row.bank_name) if row else "",
            "branch_name": bank_summary_text(row.branch_name) if row else "",
            "bank_last4": number[-4:] if number else "",
            "phone": phone if isinstance(phone, str) else "",
        }
    return out


def _registered_assignment_starts(initial):
    from .onboarding_registration_receipts import RECEIPT, original_registered_person
    from .personnel_summary import confirmed_candidate_dates

    if not initial:
        return {}
    has_prior = {
        pid
        for pid, first_from, pk in EmploymentAssignment.objects.filter(
            person_id__in=initial,
            is_primary=True,
        ).values_list("person_id", "effective_from", "pk")
        if pk != initial[pid]["pk"]
        and (first_from, pk) < (initial[pid]["effective_from"], initial[pid]["pk"])
    }
    starts = {}
    for case in PendingOnboarding.objects.filter(person_id__in=initial, details__has_key=RECEIPT):
        pid = case.person_id
        if pid in has_prior or original_registered_person(case) != pid:
            continue
        rec_info = case.details.get(RECEIPT)
        if not isinstance(rec_info, dict) or rec_info.get("state") != "registered":
            continue
        receipt = (
            OnboardingMaterialReceipt.objects.select_related("candidate")
            .filter(pk=rec_info.get("receipt_id"))
            .first()
        )
        if (
            receipt is not None
            and confirmed_candidate_dates(receipt.candidate) == initial[pid]["person__hire_date"]
        ):
            starts[pid] = initial[pid]["effective_from"]
    return starts


def _same_day_replacement(old, new, receipt):
    keys = ("company_id", "organization_id", "position_id", "manager_id")
    if not isinstance(receipt, dict):
        return False
    before = {k: old[k] for k in keys}
    after = {k: new[k] for k in keys}
    return (
        old["status"] == "CLOSED"
        and old["effective_from"] == old["effective_to"] == new["effective_from"]
        and before != after
        and all(old[k] == new[k] for k in ("employment_type", "work_location_id", "job_level"))
        and receipt.get("before") == before
        and receipt.get("after") == after
    )


def payroll_period_assignments(person_ids, start, end):
    """工资期主任职投影。仅用已应用收据还原同日替代和培训后正式建档的边界。"""
    records = defaultdict(list)
    for row in (
        EmploymentAssignment.objects.filter(
            person_id__in=person_ids,
            is_primary=True,
            status__in=("ACTIVE", "CLOSED"),
            effective_from__lte=end,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=start))
        .order_by("person_id", "effective_from", "pk")
        .values(
            "pk",
            "person_id",
            "effective_from",
            "effective_to",
            "employment_type",
            "position_name_snapshot",
            "work_location_name_snapshot",
            "person__hire_date",
            "person__created_at",
            "change_reason",
            "company_id",
            "organization_id",
            "position_id",
            "manager_id",
            "work_location_id",
            "job_level",
            "status",
        )
    ):
        records[row["person_id"]].append(row)
    from zoneinfo import ZoneInfo

    shanghai = ZoneInfo("Asia/Shanghai")
    initial = {
        pid: rows[0]
        for pid, rows in records.items()
        if rows[0]["change_reason"] == "正式入职清单建档"
        and rows[0]["person__hire_date"]
        and max(start, rows[0]["person__hire_date"]) < rows[0]["effective_from"]
        and rows[0]["person__created_at"].astimezone(shanghai).date() == rows[0]["effective_from"]
    }
    for pid, first in _registered_assignment_starts(initial).items():
        records[pid][0]["registered_from"] = first
    candidates = [
        new["pk"]
        for rows in records.values()
        for old, new in zip(rows, rows[1:], strict=False)
        if old["effective_from"] == new["effective_from"]
    ]
    receipts = dict(
        PersonnelChange.objects.filter(
            assignment_id__in=candidates,
            status="APPLIED",
            details__source="MANUAL_ASSIGNMENT",
            person_id=F("assignment__person_id"),
        ).values_list("assignment_id", "details")
    )
    for pid, rows in records.items():
        retained = []
        for row in rows:
            if (
                retained
                and row["pk"] in receipts
                and _same_day_replacement(retained[-1], row, receipts[row["pk"]])
            ):
                prior = retained.pop()
                if "registered_from" in prior:
                    row["registered_from"] = prior["registered_from"]
            retained.append(row)
        records[pid] = retained
    return records


def payroll_confirmed_exits(person_ids):
    from zoneinfo import ZoneInfo

    out = {}
    # 正式离职办理以次日零点生效，是否逾期按已核的「最后工作日」而不是次日工资月判断。
    for (
        pid,
        stamp,
        hire,
        recorded,
        receipt_person,
        receipt_status,
    ) in PersonnelChange.objects.filter(
        person_id__in=person_ids,
        person__employment_status="LEFT",
        change_type="RESIGNATION",
        status="APPLIED",
        applied_at__isnull=False,
        effective_at__isnull=False,
    ).values_list(
        "person_id",
        "effective_at",
        "person__hire_date",
        "resignation__last_working_date",
        "resignation__person_id",
        "resignation__status",
    ):
        day = stamp.astimezone(ZoneInfo("Asia/Shanghai")).date()
        if recorded is not None:
            if receipt_status != "APPLIED" or receipt_person != pid or recorded > day:
                continue
            day = recorded
        if not hire or day >= hire:
            out[pid] = max(day, out.get(pid, day))
    return out


def verified_training_payroll_owners(candidates):
    """候选人→正式人员，只接受已核预留工号或已绑定收据；来源冲突时不给归属。"""
    keys = {c.source_key: c.pk for c in candidates if c.source_key}
    ids = {c.pk for c in candidates}
    found = {}
    for key, pid, number, current in CandidateNumberReservation.objects.filter(
        source_key__in=keys, person__isnull=False
    ).values_list("source_key", "person_id", "employee_no", "person__employee_no"):
        found.setdefault(keys[key], set()).add(pid if current and current == number else None)
    for cid, pid in OnboardingMaterialReceipt.objects.filter(
        candidate_id__in=ids,
        bound_person_id__isnull=False,
        match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
        match_issue="",
    ).values_list("candidate_id", "bound_person_id"):
        found.setdefault(cid, set()).add(pid)
    return {
        cid: next(iter(pids)) for cid, pids in found.items() if len(pids) == 1 and None not in pids
    }


def _contract_company_text(details: dict) -> str:
    from .historical_contracts import HISTORICAL_SOURCE

    overrides = (
        details.get("ledger_correction")
        if isinstance(details.get("ledger_correction"), dict)
        else {}
    )
    terms = details.get("terms") if isinstance(details.get("terms"), dict) else {}
    signing = details.get("signing") if isinstance(details.get("signing"), dict) else {}
    for candidate in (
        overrides.get("affiliation"),
        details.get("signing_company"),
        details.get("signed_company"),
        terms.get("signing_company"),
        terms.get("company_name"),
        signing.get("company"),
        signing.get("signing_company"),
        # 手工补录合同单独保存合同归属。这里只提供薪资匹配依据，不改写实际签署单位。
        details.get("affiliation") if details.get("source") == HISTORICAL_SOURCE else None,
    ):
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return ""


def _company_lookup():
    """签约主体配置 → 公司，以及公司全称 ↔ 公司 ID（同名公司不参与按名称反查）。"""
    from modules.organization.models import Organization

    from ..models import ContractSigningEntityConfig

    config_companies = dict(ContractSigningEntityConfig.objects.values_list("id", "company_id"))
    names_by_id, name_to_id, duplicated = {}, {}, set()
    for company_id, name in Organization.objects.values_list(
        "organization_id", "organization_name"
    ):
        name = (name or "").strip()
        if not name:
            continue
        names_by_id[company_id] = name
        if name in name_to_id:
            duplicated.add(name)
        name_to_id[name] = company_id
    for name in duplicated:
        name_to_id.pop(name, None)
    return config_companies, name_to_id, names_by_id


def _contract_company(details: dict, lookup) -> tuple[int | None, str]:
    """识别合同签约主体：company_id → 签约主体配置 → 精确公司全称，绝不模糊匹配；
    旧合同没有这些字段时回退公司名称文本。返回 (company_id, 公司名称)。"""
    from .contract_company_resolution import _extract_contract_company_id

    config_companies, name_to_id, names_by_id = lookup
    overrides = (
        details.get("ledger_correction")
        if isinstance(details.get("ledger_correction"), dict)
        else {}
    )
    corrected_id = overrides.get("company_id")
    if overrides.get("affiliation") and corrected_id in (None, ""):
        # 台账更正只改了归属文本：以更正后的文本为准，不被原合同的 company_id 覆盖。
        text = _contract_company_text(details)
        return name_to_id.get(text), text
    facts = details if corrected_id in (None, "") else {**details, "company_id": corrected_id}
    company_id = _extract_contract_company_id(
        facts, entity_cfg_company_map=config_companies, company_name_to_id=name_to_id
    )
    if company_id in names_by_id:
        return company_id, names_by_id[company_id]
    text = _contract_company_text(details)
    return name_to_id.get(text), text


def payroll_latest_contract_companies(person_ids, *, start, end, include_conflicts=False):
    """查询工资期内最新已签主合同。需核对时保留主体缺失或同日歧义的记录，主体置空。

    主体优先按合同的 company_id / 签约主体配置识别（2.18.0 起合同只写这两项），
    旧合同再回退公司名称文本。返回 {person_id: {starts_on, company_id, company_name}}。
    """
    from .historical_contracts import _ledger_facts

    ids = set(person_ids)
    if not ids:
        return {}
    lookup = _company_lookup()
    contracts = (
        EmploymentContract.objects.filter(status="ACTIVE")
        .filter(
            Q(details__person_id__in=list(ids))
            | Q(details__person_id__in=[str(i) for i in ids])
            | Q(details__personId__in=list(ids))
            | Q(details__personId__in=[str(i) for i in ids])
        )
        .order_by("pk")
    )
    by_person: dict[int, tuple[date, dict[object, tuple[int | None, str]]]] = {}
    for c in contracts:
        raw_details = c.details if isinstance(c.details, dict) else {}
        if raw_details.get("ledger_deleted") is True:
            continue
        d = _ledger_facts(c) if isinstance(c.details, dict) else {}
        terms = d.get("terms") or {}
        if not _signed(c) or is_main_contract(d) is not True or not isinstance(terms, dict):
            continue
        try:
            pid = int(d.get("person_id", d.get("personId")))
        except (TypeError, ValueError):
            continue
        if pid not in ids:
            continue
        starts_on = _day(terms.get("starts_on"))
        ends_on = _day(terms.get("ends_on"))
        stop = _day(terms.get("termination_effective_on"))
        replace = _day(terms.get("replacement_effective_on"))
        company_id, company_name = _contract_company(d, lookup)
        if (
            not starts_on
            or (not company_name and not include_conflicts)
            or starts_on > end
            or (ends_on and ends_on < start)
            or (stop and stop <= start)
            or (replace and replace <= start)
        ):
            continue
        # 同一公司无论按 ID 还是按精确全称识别，都只算一个主体。
        key = company_id if company_id is not None else company_name
        current = by_person.get(pid)
        if current is None or starts_on > current[0]:
            by_person[pid] = (starts_on, {key: (company_id, company_name)})
        elif starts_on == current[0]:
            current[1][key] = (company_id, company_name)
    result = {}
    for pid, (starts_on, companies) in by_person.items():
        if len(companies) != 1 and not include_conflicts:
            continue
        company_id, company_name = (
            next(iter(companies.values())) if len(companies) == 1 else (None, "")
        )
        resolved = bool(company_name)
        result[pid] = {
            "starts_on": starts_on,
            "company_id": company_id if resolved else None,
            "company_name": company_name if resolved else None,
        }
    return result


def payroll_trial_person_meta(person_ids, *, as_of):
    """工资试算只读非敏感基础列（D 入职编号、K 合同开始时间），不读取或解密银行卡与证件。"""
    from .historical_contracts import _ledger_facts

    ids = set(person_ids)
    if not ids:
        return {}
    contracts = (
        EmploymentContract.objects.filter(status="ACTIVE")
        .filter(
            Q(details__person_id__in=list(ids))
            | Q(details__person_id__in=[str(i) for i in ids])
            | Q(details__personId__in=list(ids))
            | Q(details__personId__in=[str(i) for i in ids])
        )
        .order_by("pk")
    )
    starts: dict[int, set[date]] = {}
    for c in contracts:
        raw_details = c.details if isinstance(c.details, dict) else {}
        if raw_details.get("ledger_deleted") is True:
            continue
        d = _ledger_facts(c) if isinstance(c.details, dict) else {}
        terms = d.get("terms") or {}
        if not _signed(c) or is_main_contract(d) is not True or not isinstance(terms, dict):
            continue
        try:
            pid = int(d.get("person_id", d.get("personId")))
        except (TypeError, ValueError):
            continue
        if pid not in ids:
            continue
        start = _day(terms.get("starts_on"))
        end = _day(terms.get("ends_on"))
        stop = _day(terms.get("termination_effective_on"))
        replace = _day(terms.get("replacement_effective_on"))
        if (
            start
            and start <= as_of
            and (not end or end >= as_of)
            and (not stop or stop > as_of)
            and (not replace or replace > as_of)
        ):
            starts.setdefault(pid, set()).add(start)
    has_onboarding = set(
        PendingOnboarding.objects.filter(person_id__in=ids).values_list("person_id", flat=True)
    )
    recruitments: dict[int, str] = {}
    for pid in has_onboarding:
        state, intake = _verified_intake(pid)
        if state == "AVAILABLE" and intake and intake.recruitment_number:
            recruitments[pid] = intake.recruitment_number
    return {
        pid: {
            "recruitment_number": recruitments.get(pid),
            "contract_start": next(iter(dates)).isoformat() if len(dates) == 1 else None,
        }
        for pid in ids
        for dates in (starts.get(pid, set()),)
    }
