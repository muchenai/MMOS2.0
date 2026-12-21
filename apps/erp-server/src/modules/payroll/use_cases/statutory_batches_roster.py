"""从封口名单与权威档案取证。绝不按姓名查询 HR，也不把发薪主体当作缴存主体。"""

import calendar
from collections import defaultdict
from dataclasses import dataclass

from django.db.models import Exists, OuterRef, Q
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from ..models import (
    PayrollEntity,
    PayrollPersonIdentity,
    PayrollPersonProfile,
    PayrollProfileVersion,
)
from .close_entity_weights import approved_payday, configured_close_period, configured_tax_split
from .payroll_identity import decrypt_id_number, id_number_digest_for_lookup
from .rate_evidence import approved_exception_people, rate_entries, trial_people
from .split_tax_basis import TaxBasis, build_plans, owner_set, part_set
from .split_tax_sources import batch_class
from .statutory_batches_config import ImportConfig, current_config, digest
from .statutory_import import MAX_CANDIDATES, StatutoryCandidate
from .whole_tax_basis import WholeTaxBasis, freeze_basis, whole_tax_scope


@dataclass(frozen=True, repr=False)
class Evidence:
    config: ImportConfig
    roster: tuple[StatutoryCandidate, ...]
    fingerprint: str
    issues: tuple[str, ...]
    tax_plans: dict[int, TaxBasis]
    whole_bases: dict[int, WholeTaxBasis]


@sensitive_variables()
def collect_evidence(
    cycle, entity_id, fee_month, *, lock, tax_sources=(), whole_people=None, wage_people=None
):
    # 新的有效版本/身份也要受约束：先锁其 FK 父记录，再锁已有生效版本和证件。
    def records(qs):
        return qs.select_for_update(of=("self",)) if lock else qs

    month = cycle.month
    cfg = current_config(entity_id, month, fee_month)
    from .coverage_history import receipt_scope

    receipt_people, sealed_only, receipt_refs, receipt_issues = {}, set(), [], []
    if whole_people is None:
        cfg, receipt_people, sealed_only, receipt_refs, receipt_issues = receipt_scope(
            cfg, entity_id, fee_month, lock=lock
        )
    tax_period, fund_period = cfg.periods.get("TAX"), cfg.periods.get("FUND")
    pay_entities = tax_period.members if tax_period else frozenset()
    fund_people = fund_period.members if fund_period else frozenset()
    entity_ids = pay_entities | {entity_id}
    split_policy = configured_tax_split(month.strftime("%Y-%m")) if tax_period else None
    locked_entities = set(entity_ids)
    if split_policy:
        for owner, period in cfg.tax_periods.items():
            locked_entities.add(owner)
            locked_entities.update(period.members)
    entities = list(
        records(PayrollEntity.objects.filter(pk__in=locked_entities))
        .order_by("pk")
        .values_list("pk", "is_enabled", "version")
    )
    enabled = {pk for pk, active, _ in entities if active}
    if entity_id not in {pk for pk, _, _ in entities}:
        raise HttpError(404, "薪税主体不存在")
    issues = [*cfg.issues, *receipt_issues]
    if not entity_ids <= enabled:
        issues.append("entity_disabled_or_missing")
    end = month.replace(day=calendar.monthrange(month.year, month.month)[1])
    close_period = configured_close_period(month.strftime("%Y-%m"))
    policy = close_period.get("tax") if isinstance(close_period, dict) else None
    anchor = end
    if tax_period and isinstance(policy, dict) and policy.get("switch") == "PAY_DATE":
        try:
            anchor = approved_payday(close_period, end)
        except HttpError:
            issues.append("tax_pay_date_unconfirmed")
    active = PayrollProfileVersion.objects.filter(
        status__in=("EFFECTIVE", "CONFLICT_PENDING"), effective_from__lte=anchor
    ).filter(Q(effective_to__gte=month) | Q(effective_to__isnull=True))
    mapped_ids = active.filter(payroll_entity_id__in=pay_entities).values("profile__person_id")
    # 当前主档没有任何当月版本时只能否决同名自动绑定，绝不能据此证明历史税类。
    unversioned = (
        PayrollPersonProfile.objects.filter(payroll_entity_id__in=pay_entities)
        .filter(~Exists(active.filter(profile_id=OuterRef("pk"))))
        .values("person_id")
    )
    filings = {}
    if tax_period and whole_people is None:
        from .filing_read import confirmed_income

        filings = confirmed_income(month)
    filed_here = {
        pid
        for pid, filing in filings.items()
        if any(p["entity_id"] == entity_id for p in filing["parts"])
    }
    contract_entity_by_pid: dict[int, int] = {}
    if tax_period and (
        policy is None
        or (
            isinstance(policy, dict)
            and policy.get("switch") == "NEW_ENTITY"
            and policy.get("basis") in (None, "PAYROLL_PROFILE")
        )
    ):
        from modules.hr.services import payroll_latest_contract_companies

        from .close_entity_weights import resolve_latest_profile_entity, unique_entity_ids_by_name

        enabled_names = dict(
            PayrollEntity.objects.filter(is_enabled=True).values_list("pk", "name")
        )
        entity_id_by_name = unique_entity_ids_by_name(enabled_names)
        fusion_pids = list(cycle.fusion_rows.values_list("person_id", flat=True))
        if fusion_pids and entity_id_by_name:
            contracts = payroll_latest_contract_companies(fusion_pids, start=month, end=end)
            if contracts:
                latest_by_pid = {}
                for ver in (
                    active.filter(profile__person_id__in=list(contracts))
                    .only(
                        "profile__person_id",
                        "payroll_entity_id",
                        "payroll_entity_name_snapshot",
                        "entity_effective_from",
                        "effective_from",
                        "version_no",
                        "change_type",
                    )
                    .order_by("profile__person_id", "effective_from", "sort_order", "pk")
                ):
                    latest_by_pid[ver.profile.person_id] = ver
                for pid, c_info in contracts.items():
                    ver = latest_by_pid.get(pid)
                    if ver is not None:
                        resolved_eid, _ = resolve_latest_profile_entity(
                            ver, c_info, entity_id_by_name
                        )
                    else:
                        resolved_eid = entity_id_by_name.get(c_info.get("company_name") or "")
                    if resolved_eid in pay_entities:
                        contract_entity_by_pid[pid] = resolved_eid
    scope = cycle.fusion_rows.filter(
        Q(person_id__in=filed_here)
        | Q(person_id__in=mapped_ids)
        | Q(person_id__in=fund_people)
        | Q(person_id__in=unversioned)
        | Q(person_id__in=list(contract_entity_by_pid))
    )
    if whole_people is not None:
        scope = scope.filter(person_id__in=whole_people)
    sealed = {
        p: (n, name)
        for p, n, name in records(scope)
        .order_by("person_id")
        .values_list("person_id", "employee_no", "person_name")[: MAX_CANDIDATES + 1]
    }
    if len(sealed) > MAX_CANDIDATES:
        raise HttpError(422, "核定主体范围超过批次名单限额")
    # 核准服务已核实真实离职或有效兼职协议及已核补扣事实；另约束本月、本主体的档案。
    exceptions = approved_exception_people(cycle) - sealed.keys() if tax_period else set()
    if whole_people is not None:
        exceptions &= whole_people
    if exceptions:
        exceptions = set(
            active.filter(
                Q(payroll_entity_id__in=pay_entities) | Q(profile__person_id__in=filed_here),
                profile__person_id__in=exceptions,
            ).values_list("profile__person_id", flat=True)
        )
    tax_roster = set(sealed) | exceptions
    participants = tax_roster | set(receipt_people)
    if len(participants) > MAX_CANDIDATES:
        raise HttpError(422, "核定主体范围超过批次名单限额")
    people = list(records(trial_people().filter(pk__in=participants)).order_by("pk"))
    profiles = list(
        records(PayrollPersonProfile.objects.filter(person_id__in=tax_roster))
        .order_by("pk")
        .values_list("pk", "person_id", "payroll_entity_id")
    )
    profile_owner = {pk: pid for pk, pid, _ in profiles}
    current_pay_scope = {pid for _, pid, owner in profiles if owner in pay_entities}
    by_person = defaultdict(list)
    versions = (
        records(active.filter(profile_id__in=profile_owner))
        .only(
            "profile_id",
            "payroll_entity_id",
            "tax_type",
            "effective_from",
            "effective_to",
            "version_no",
            "status",
        )
        .order_by("profile_id", "effective_from", "sort_order", "pk")
    )
    for v in versions:
        by_person[profile_owner[v.profile_id]].append(v)
    identities = {
        i.person_id: i
        for i in records(PayrollPersonIdentity.objects.filter(person_id__in=participants)).order_by(
            "pk"
        )
    }
    # AU 只读取试算的扣款前小计；此入口不可读取 AV/AZ，避免递归。
    from .monthly_salary_trial import taxable_wages_for_people

    owners = (
        {pid: owner_set(split_policy, vs) for pid, vs in by_person.items()} if split_policy else {}
    )
    split_ids = {
        pid for pid, vs in by_person.items() if split_policy and len(part_set(split_policy, vs)) > 1
    }
    split_ids -= filings.keys()
    plans = build_plans(
        cycle,
        fee_month,
        cfg,
        [p for p in people if p.pk in split_ids] if whole_people is None else [],
        by_person=by_person,
        enabled=enabled,
        identity_keys={pid: i.id_number_digest for pid, i in identities.items()},
    )
    batch_type = (
        batch_class(tax_sources, tax_period)
        if any(len(plan.types_for(entity_id)) > 1 for plan in plans.values())
        else None
    )
    whole_ids = tax_roster - split_ids - filings.keys()
    if wage_people is not None:
        whole_ids &= wage_people
    wages = taxable_wages_for_people(month, list(whole_ids)) if whole_ids else {}
    whole_bases = {}
    roster, fingerprints = [], []
    for p in people:
        versions = by_person[p.pk]
        is_tax = (
            any(v.payroll_entity_id in pay_entities for v in versions)
            or p.pk in contract_entity_by_pid
            or (not versions and p.pk in current_pay_scope)
        )
        scope = (
            whole_tax_scope(
                close_period,
                versions,
                p,
                month,
                anchor,
                entity_id,
                pay_entities,
                enabled,
                contract_entity_id=contract_entity_by_pid.get(p.pk),
            )
            if is_tax and p.pk not in split_ids
            else None
        )
        tax_type = basis_input = None
        if scope:
            resolved_owner, tax_type, basis_input = scope
            is_tax = resolved_owner == entity_id
        if split_policy and is_tax:
            keys = owners.get(p.pk, set())
            if not keys:
                tax_type = None
            elif entity_id not in keys:
                is_tax, tax_type = False, None
            elif p.pk in split_ids:
                plan = plans.get(p.pk)
                types = plan.types_for(entity_id) if plan else set()
                tax_type = (
                    next(iter(types))
                    if len(types) == 1
                    else batch_type
                    if batch_type in types
                    else None
                )
                if tax_type:
                    wages[p.pk] = plan.amounts[entity_id, tax_type]
        filing = filings.get(p.pk)
        if filing:
            is_tax = p.pk in filed_here
            wages[p.pk] = filing["au"] if is_tax else None
            basis_input = None
        identity = identities.get(p.pk)
        doc = None
        if identity:
            try:
                decoded = decrypt_id_number(identity)
                if id_number_digest_for_lookup(decoded) == identity.id_number_digest:
                    doc = decoded
            except HttpError:
                # 提示缺少权威证件，不把原始解密异常或号码写进批次。
                pass
        stable_person = (
            sealed.get(p.pk) == (p.employee_no, p.name)
            if p.pk in sealed
            else p.pk in receipt_people or p.pk in exceptions
        )
        if whole_people is None and not stable_person and "sealed_identity_mismatch" not in issues:
            issues.append("sealed_identity_mismatch")
        c = StatutoryCandidate(
            person_id=p.pk,
            employee_no=p.employee_no or "",
            name=p.name,
            document_number=doc if stable_person else None,
            month=month,
            on_payroll=is_tax,
            tax_entity_id=entity_id if is_tax else None,
            tax_type=tax_type,
            taxable_wage=wages.get(p.pk),
            fund_entity_id=entity_id
            if p.pk in fund_people and (p.pk in sealed or p.pk in receipt_people)
            else None,
            fund_sealed_only=p.pk in sealed_only,
            fund_normal_receipt=receipt_people.get(p.pk, {}).get("normal_receipt"),
            fund_backpay_receipt=receipt_people.get(p.pk, {}).get("backpay_receipt"),
            tax_scope_verified=(tax_type is not None or filing is not None) and stable_person,
            filing=filing if is_tax else None,
            requires_labor_filing=bool(tax_period and tax_period.allow_any_source),
        )
        roster.append(c)
        if basis_input and tax_type and c.document_number and stable_person:
            whole_bases[p.pk] = freeze_basis(
                basis_input, cycle, c, identity.id_number_digest, fee_month, tax_period
            )
        if whole_people is not None:
            continue  # 已确认整月原件只比较本人依据，无需重建整批预检指纹。
        fingerprints.append(
            (
                p.pk,
                p.employee_no,
                p.name,
                sealed.get(p.pk),
                identity.id_number_digest if identity else None,
                bool(doc),
                str(c.taxable_wage) if c.taxable_wage is not None else None,
                tax_type,
                c.fund_entity_id,
                [
                    (
                        v.pk,
                        v.version_no,
                        v.status,
                        v.payroll_entity_id,
                        v.tax_type,
                        str(v.effective_from),
                        str(v.effective_to),
                    )
                    for v in versions
                ],
            )
        )
    if whole_people is not None:
        return Evidence(cfg, tuple(roster), "", tuple(issues), {}, whole_bases)

    from django.conf import settings

    from ..models import MonthlySalaryAdjustment

    # 即使新修订金额相同，已更换来源版本或发布件也不能沿用旧的个税核验依据。
    tax_inputs = []
    if tax_period:
        from modules.organization.services import payroll_statutory_paid_authority

        month_key = month.strftime("%Y-%m")
        tax_inputs = [
            settings.PAYROLL_MONTHLY_SOURCE_RELEASES.get(month_key),
            payroll_statutory_paid_authority(month_key),
            list(
                MonthlySalaryAdjustment.objects.filter(draft__cycle=cycle, person_id__in=sealed)
                .order_by("person_id", "-version")
                .distinct("person_id")
                .values_list("person_id", "version")
            ),
        ]
    evidence = [
        cycle.pk,
        cycle.version,
        cycle.status,
        str(cycle.sealed_at),
        entities,
        fingerprints,
        tax_inputs,
    ]
    if receipt_refs:
        evidence.append(receipt_refs)
    approvals = rate_entries(cycle) if tax_period else {}
    used_approvals = [
        (pid, approvals[str(pid)]) for pid in sorted(tax_roster) if str(pid) in approvals
    ]
    if used_approvals:
        evidence.append(used_approvals)
    if filed_here:
        evidence.append(
            [(pid, filings[pid]["version"], filings[pid]["valid"]) for pid in sorted(filed_here)]
        )
    if plans:
        evidence.append(sorted((pid, plan.fingerprint) for pid, plan in plans.items()))
    if whole_bases:
        evidence.append(sorted((pid, basis.fingerprint) for pid, basis in whole_bases.items()))
    return Evidence(
        cfg, tuple(roster), digest("roster", evidence), tuple(issues), plans, whole_bases
    )
