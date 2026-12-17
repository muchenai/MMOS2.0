"""核对完整工资月，只向通知服务返回版本和阻断类别。"""

from dataclasses import dataclass
from decimal import Decimal, localcontext
from itertools import batched

from django.db.models import Exists, OuterRef
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from ..models import (
    MonthlyPayrollDraft,
    PayrollClosingNotice,
    PayrollPersonIdentity,
    PayrollStatutoryFile,
    PayrollStatutoryRow,
)
from .monthly_adjustments import draft_month
from .monthly_reconciliation import consistent_read
from .monthly_salary_inputs import DEDUCTIONS, confirmed_source_inputs
from .monthly_salary_trial import _build_trial_rows, _month_queries
from .monthly_source_releases import published_people, source_read_scope
from .payroll_identity import (
    ID_CARD_PATTERN,
    decrypt_id_number,
    id_number_digest_for_lookup,
    mask_id_number,
)
from .statutory_batches_config import current_config
from .statutory_batches_read import reconciled_fund_payments

Kind = PayrollClosingNotice.Kind
BALANCE_COLUMNS = ("AU", "AS", "BA", "BB")
SOCIAL_COLUMNS = ("AW", "AX", "AY")


@dataclass(frozen=True)
class Preflight:
    cycle_id: int
    cycle_version: int
    revision: int
    reasons: frozenset[str]


@sensitive_variables()
def _verified(identity):
    if identity is None:
        return False
    try:
        number = decrypt_id_number(identity)
    except HttpError:
        return False
    return bool(
        ID_CARD_PATTERN.fullmatch(number)
        and identity.id_number_digest
        and id_number_digest_for_lookup(number) == identity.id_number_digest
        and mask_id_number(number) == identity.id_number_masked
    )


def _import_reasons(month):
    """只认当前核准来源的最新预检；替换的文件和旧预检不再代表待办。"""
    issues = {
        "fund_amount_mismatch": Kind.BENEFIT_DIFFERENCE,
        "invalid_document": Kind.IDENTITY_UNVERIFIED,
        "duplicate_identity_document": Kind.IDENTITY_UNVERIFIED,
        "candidate_identity_incomplete": Kind.IDENTITY_UNVERIFIED,
    }
    newer = PayrollStatutoryFile.objects.filter(
        fingerprint=OuterRef("file__fingerprint"),
        batch__entity_id=OuterRef("file__batch__entity_id"),
        batch__salary_month=month,
        batch__fee_month=OuterRef("file__batch__fee_month"),
        batch_id__gt=OuterRef("file__batch_id"),
    )
    rows = (
        PayrollStatutoryRow.objects.filter(
            file__batch__salary_month=month, file__batch__status="REVIEW", issue__in=issues
        )
        .filter(~Exists(newer))
        .values_list(
            "file__batch__entity_id",
            "file__batch__fee_month",
            "file__template",
            "file__fingerprint",
            "issue",
        )
        .distinct()
    )
    reasons, configs = set(), {}
    for owner, fee, template, fingerprint, issue in rows:
        if (owner, fee) not in configs:
            configs[owner, fee] = current_config(owner, month, fee)
        config = configs[owner, fee]
        period = config.periods.get("FUND" if template.startswith("FUND_") else "TAX")
        if not config.issues and period and fingerprint in period.sources:
            reasons.add(issues[issue])
    return reasons


def _fund_evidence(month, ids):
    # 以原始确认批次/人员/类型配对，比对实缴明细，不把补缴再算入正常缴存。
    payments, incomplete = reconciled_fund_payments(month, ids)
    if incomplete:
        return {}, True
    amounts = {
        pid: (sum(row.personal for row in rows), sum(row.employer for row in rows))
        for pid, rows in payments.items()
    }
    posted = {
        (row.batch_id, pid, row.kind): (row.personal, row.employer)
        for pid, rows in payments.items()
        for row in rows
    }
    lines = PayrollStatutoryRow.objects.filter(
        file__batch_id__in={bid for bid, _, _ in posted},
        file__claimed=True,
        file__template__startswith="FUND_",
        person_id__in=ids,
        issue="",
    ).values_list(
        "file__batch_id",
        "person_id",
        "file__fund_source__contribution_type",
        "sealed",
        "reported_personal",
        "reported_employer",
    )
    for bid, pid, kind, sealed, personal, employer in lines:
        actual = posted.get((bid, pid, kind or "NORMAL"))
        if actual and any(
            amount is not None and raw is not None and amount != (0 if sealed else raw)
            for amount, raw in zip(actual, (personal, employer), strict=True)
        ):
            return amounts, True
    return amounts, False


def _benefit_difference(row, social, fund, no_fund=None):
    if "insurance" in social.blocked_sources:
        return True
    if no_fund is not None and no_fund.get("conflict"):
        return True
    cols = row["columns"]
    if fund is not None:
        personal, employer = fund
        if cols.get("AZ") is not None and Decimal(cols["AZ"]) != personal:
            return True
        if "cost_allocations" in row:
            # 固化行已把单位费用分到项目；试算行尚无成本分摊。
            try:
                frozen = sum(Decimal(part["employer_fund"]) for part in row["cost_allocations"])
            except (ArithmeticError, KeyError, TypeError, ValueError):
                return True
            if frozen != employer:
                return True
    elif cols.get("AZ") is not None:
        if no_fund is None or Decimal(cols["AZ"]) != 0:
            return True
        if "cost_allocations" in row:
            try:
                frozen = sum(Decimal(part["employer_fund"]) for part in row["cost_allocations"])
            except (ArithmeticError, KeyError, TypeError, ValueError):
                return True
            if frozen != 0:
                return True
    fee = social.references.get("social_fee_month")
    if not fee or row.get("source_refs", {}).get("social_fee_month") != fee:
        return False
    borne = row.get("company_borne_breakdown", {})
    return any(
        k in social.values
        and cols.get(k) is not None
        and social.values[k] != Decimal(cols[k]) + Decimal(borne.get(k, 0))
        for k in SOCIAL_COLUMNS
    )


def _benefits_differ(month, rows):
    from .close_fund_exclusions import verified_noncontributors

    ids = {r["person_id"] for r in rows}
    fund, differs = _fund_evidence(month, ids)
    if differs:
        return True
    no_fund = verified_noncontributors(month, ids)
    social = confirmed_source_inputs(month, ids)
    return any(
        _benefit_difference(
            r, social[r["person_id"]], fund.get(r["person_id"]), no_fund.get(r["person_id"])
        )
        for r in rows
    )


@sensitive_variables()
def require_reconciled_benefits(month, rows):
    """锁账/试算共用的只读门禁；不初始化草稿，不发送通知，也不反调试算或关账。"""
    month = draft_month(month)
    with consistent_read(), source_read_scope(), localcontext(prec=48):
        if Kind.BENEFIT_DIFFERENCE in _import_reasons(month) or any(
            _benefits_differ(month, page) for page in batched(rows, 100, strict=False)
        ):
            raise HttpError(409, "五险或公积金对账有差额")


def _negative(cols):
    if cols.get("BB") is not None and Decimal(cols["BB"]) < 0:
        return True
    # 负实发时公式会保留空 BB。按豁免和公司承担处理后的实际代扣复核。
    return all(cols.get(k) is not None for k in ("AU", "AS", *DEDUCTIONS)) and (
        Decimal(cols["AU"]) - Decimal(cols["AS"]) < sum(Decimal(cols[k]) for k in DEDUCTIONS)
    )


class MonthBalance:
    def __init__(self):
        self.totals = dict.fromkeys(BALANCE_COLUMNS, Decimal(0))
        self.complete = True

    def add(self, cols):
        if any(cols.get(k) is None for k in BALANCE_COLUMNS):
            self.complete = False
        elif self.complete:
            for k in BALANCE_COLUMNS:
                self.totals[k] += Decimal(cols[k])

    def differs(self, declared=None):
        if not self.complete:
            return False
        t = self.totals
        if t["AU"] - t["AS"] - t["BA"] != t["BB"]:
            return True
        return (
            declared is not None
            and all(declared.get(k) is not None for k in t)
            and any(t[k] != Decimal(declared[k]) for k in t)
        )


@sensitive_variables()
def inspect_month(month, *, reason=None):
    from .salary_closing import calculated_salary_snapshot

    with consistent_read(), source_read_scope(), localcontext(prec=48):
        cycle, versions, people, end = _month_queries(month)
        if cycle is None:
            return None
        draft = MonthlyPayrollDraft.objects.filter(cycle=cycle).first()
        if draft and draft.state == "LOCKED":
            return None
        revision = draft.revision if draft else 0
        check_id = reason in (None, Kind.IDENTITY_UNVERIFIED)
        check_benefits = reason in (None, Kind.BENEFIT_DIFFERENCE)
        check_balance = reason in (None, Kind.MONTH_DIFFERENCE)
        reasons = _import_reasons(month) if check_id or check_benefits else set()
        snapshot = (
            calculated_salary_snapshot(month)
            if (check_benefits or check_balance) and draft and draft.state == "CALCULATED"
            else None
        )
        frozen = {r["person_id"]: r for r in snapshot["rows"]} if snapshot else {}
        claimed, complete = published_people(month) if check_balance else (set(), False)
        seen, digests = set(), set()
        live_balance, frozen_balance = MonthBalance(), MonthBalance()
        last = 0
        while page := list(people.filter(pk__gt=last).order_by("pk")[:100]):
            ids = [p.pk for p in page]
            last = ids[-1]
            if check_id and Kind.IDENTITY_UNVERIFIED not in reasons:
                identities = PayrollPersonIdentity.objects.in_bulk(ids, field_name="person_id")
                for pid in ids:
                    identity = identities.get(pid)
                    if not _verified(identity) or identity.id_number_digest in digests:
                        reasons.add(Kind.IDENTITY_UNVERIFIED)
                        break
                    digests.add(identity.id_number_digest)
            if reason in reasons:
                break
            if reason == Kind.IDENTITY_UNVERIFIED:
                continue
            entries = _build_trial_rows(cycle, versions, page, month, end)
            if (
                check_benefits
                and Kind.BENEFIT_DIFFERENCE not in reasons
                and _benefits_differ(
                    month, [*entries, *(frozen[pid] for pid in ids if pid in frozen)]
                )
            ):
                reasons.add(Kind.BENEFIT_DIFFERENCE)
            for row in entries:
                cols, pid = row["columns"], row["person_id"]
                seen.add(pid)
                if cols["AU"] is not None and Decimal(cols["AU"]) > 5000 and cols["AV"] is None:
                    reasons.add(Kind.TAX_MISSING)
                if _negative(cols):
                    reasons.add(Kind.NEGATIVE_NET)
                if check_balance:
                    live_balance.add(cols)
                    saved = frozen.get(pid)
                    if saved:
                        frozen_balance.add(saved["columns"])
            if reason in reasons:
                break
        if (
            seen
            and complete
            and claimed <= seen
            and live_balance.complete
            and (
                live_balance.differs()
                or (
                    snapshot
                    and seen == frozen.keys()
                    and len(seen) == len(snapshot["rows"])
                    and frozen_balance.differs(snapshot["totals"])
                )
            )
        ):
            reasons.add(Kind.MONTH_DIFFERENCE)
        return Preflight(cycle.pk, cycle.version, revision, frozenset(reasons))
