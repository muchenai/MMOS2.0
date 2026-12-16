"""从封口名单与权威档案取证。绝不按姓名查询 HR，也不把发薪主体当作缴存主体。"""

import calendar
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta

from django.db.models import Exists, OuterRef, Q
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.hr.models import Person

from ..models import (
    PayrollEntity,
    PayrollPersonIdentity,
    PayrollPersonProfile,
    PayrollProfileVersion,
)
from .payroll_identity import decrypt_id_number, id_number_digest_for_lookup
from .statutory_batches_config import ImportConfig, current_config, digest
from .statutory_import import MAX_CANDIDATES, StatutoryCandidate

TAX_LABELS = {
    "WAGES_SALARIES": "工资薪金",
    "NON_CONTINUOUS_LABOR": "非连续劳务",
    "CONTINUOUS_LABOR": "连续劳务",
}


@dataclass(frozen=True, repr=False)
class Evidence:
    config: ImportConfig
    roster: tuple[StatutoryCandidate, ...]
    fingerprint: str
    issues: tuple[str, ...]


def _stable_tax_type(versions, payroll_entities, start, end):
    # 不沿用「当前」主档覆盖历史月，不用末段冒充整月。新进员工从实际入职日开始。
    if not versions or start > end:
        return None
    covered = None
    entity, tax_type = versions[0].payroll_entity_id, versions[0].tax_type
    for v in versions:
        left, right = max(start, v.effective_from), min(end, v.effective_to or end)
        if (
            v.status != PayrollProfileVersion.Status.EFFECTIVE
            or v.payroll_entity_id not in payroll_entities
            or v.payroll_entity_id != entity
            or v.tax_type != tax_type
            or left > right
            or covered == end
            or left != (start if covered is None else covered + timedelta(days=1))
        ):
            return None
        covered = right
    return TAX_LABELS.get(tax_type) if covered == end else None


@sensitive_variables()
def collect_evidence(cycle, entity_id, fee_month, *, lock):
    # 新的有效版本/身份也要受约束：先锁其 FK 父记录，再锁已有生效版本和证件。
    def records(qs):
        return qs.select_for_update(of=("self",)) if lock else qs

    month = cycle.month
    cfg = current_config(entity_id, month, fee_month)
    tax_period, fund_period = cfg.periods.get("TAX"), cfg.periods.get("FUND")
    pay_entities = tax_period.members if tax_period else frozenset()
    fund_people = fund_period.members if fund_period else frozenset()
    entity_ids = pay_entities | {entity_id}
    entities = list(
        records(PayrollEntity.objects.filter(pk__in=entity_ids))
        .order_by("pk")
        .values_list("pk", "is_enabled", "version")
    )
    enabled = {pk for pk, active, _ in entities if active}
    if entity_id not in {pk for pk, _, _ in entities}:
        raise HttpError(404, "薪税主体不存在")
    issues = list(cfg.issues)
    if enabled != entity_ids:
        issues.append("entity_disabled_or_missing")
    end = month.replace(day=calendar.monthrange(month.year, month.month)[1])
    active = PayrollProfileVersion.objects.filter(
        status__in=("EFFECTIVE", "CONFLICT_PENDING"), effective_from__lte=end
    ).filter(Q(effective_to__gte=month) | Q(effective_to__isnull=True))
    mapped_ids = active.filter(payroll_entity_id__in=pay_entities).values("profile__person_id")
    # 当前主档没有任何当月版本时只能否决同名自动绑定，绝不能据此证明历史税类。
    unversioned = (
        PayrollPersonProfile.objects.filter(payroll_entity_id__in=pay_entities)
        .filter(~Exists(active.filter(profile_id=OuterRef("pk"))))
        .values("person_id")
    )
    scope = cycle.fusion_rows.filter(
        Q(person_id__in=mapped_ids) | Q(person_id__in=fund_people) | Q(person_id__in=unversioned)
    )
    sealed = {
        p: (n, name)
        for p, n, name in records(scope)
        .order_by("person_id")
        .values_list("person_id", "employee_no", "person_name")[: MAX_CANDIDATES + 1]
    }
    if len(sealed) > MAX_CANDIDATES:
        raise HttpError(422, "核定主体范围超过批次名单限额")
    people = list(
        records(Person.objects.filter(pk__in=sealed))
        .only("person_id", "employee_no", "name", "hire_date")
        .order_by("pk")
    )
    profiles = list(
        records(PayrollPersonProfile.objects.filter(person_id__in=sealed))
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
        for i in records(PayrollPersonIdentity.objects.filter(person_id__in=sealed)).order_by("pk")
    }
    # AU 只读取试算的扣款前小计；此入口不可读取 AV/AZ，避免递归。
    from .monthly_salary_trial import taxable_wages_for_people

    wages = taxable_wages_for_people(month, list(sealed)) if sealed else {}
    roster, fingerprints = [], []
    for p in people:
        versions = by_person[p.pk]
        is_tax = any(v.payroll_entity_id in pay_entities for v in versions) or (
            not versions and p.pk in current_pay_scope
        )
        tax_type = (
            _stable_tax_type(versions, pay_entities, max(month, p.hire_date or month), end)
            if is_tax
            else None
        )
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
        stable_person = sealed[p.pk] == (p.employee_no, p.name)
        if not stable_person and "sealed_identity_mismatch" not in issues:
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
            fund_entity_id=entity_id if p.pk in fund_people else None,
            tax_scope_verified=tax_type is not None and stable_person,
        )
        roster.append(c)
        fingerprints.append(
            (
                p.pk,
                p.employee_no,
                p.name,
                sealed[p.pk],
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
    from django.conf import settings

    from ..models import MonthlySalaryAdjustment

    # 即使新修订金额相同，已更换来源版本或发布件也不能沿用旧的个税核验依据。
    tax_inputs = []
    if tax_period:
        month_key = month.strftime("%Y-%m")
        tax_inputs = [
            settings.PAYROLL_MONTHLY_SOURCE_RELEASES.get(month_key),
            settings.PAYROLL_STATUTORY_PAID_CALENDAR.get(month_key),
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
    return Evidence(cfg, tuple(roster), digest("roster", evidence), tuple(issues))
