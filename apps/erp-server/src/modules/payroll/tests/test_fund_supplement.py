"""正常与补缴共享一次工资月事务，但各自按费款月、身份、来源和回执防重。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from hashlib import sha256
from threading import Barrier

import pytest
from django.db import IntegrityError, close_old_connections, connections, transaction
from django.utils import timezone
from ninja.errors import HttpError

from modules.payroll import coverage_services as coverage
from modules.payroll import models as m
from modules.payroll.models.benefit_coverage import (
    CoverageFundContribution,
    CoverageProfile,
    CoverageTask,
)
from modules.payroll.tests import test_statutory_batches as statutory
from modules.payroll.tests.test_benefit_coverage import (
    DAY,
    MONTH,
    generate,
    human,
    set_fund,
    success,
    write,
)
from modules.payroll.tests.test_benefit_coverage import env as env
from modules.payroll.tests.test_statutory_import import chengdu
from modules.payroll.use_cases import statutory_batches_read as fund_read
from modules.payroll.use_cases.close_notice_preflight import require_reconciled_benefits
from modules.payroll.use_cases.payroll_identity import save_person_identity
from modules.payroll.use_cases.statutory_batches_read import (
    confirmed_deduction_context,
    confirmed_deductions_for_people,
)

pytestmark = pytest.mark.django_db


def prepare(env, settings, monkeypatch, *, backpay=True):
    actor, ent = env
    employee = human(env)
    generate(actor, "FUND")
    profile = CoverageProfile.objects.get()
    set_fund(actor, profile)
    success(actor, "FUND", profile.tasks.get())
    profile.refresh_from_db()
    if backpay:
        req = write(
            actor,
            "FUND",
            "request",
            profile_id=profile.pk,
            expected_version=profile.version,
            action="BACKPAY",
            event_on=DAY,
            fee_month="2026-12",
            reason="合成补缴依据",
        )
        success(actor, "FUND", CoverageTask.objects.get(pk=req["object_id"]))
    cycle = m.PayrollAttendanceCycle.objects.create(
        month=MONTH, status="SEALED", sealed_at=timezone.now()
    )
    doc = "00123TESTPASSPORT"
    save_person_identity(person_id=employee.pk, id_number=doc, actor=actor)
    common = {"month": "2026-12", "doc": doc, "name": employee.name, "status": "合成在缴"}
    a = chengdu(**common, amounts=("7.00", "5.00", "12.00"))
    b = chengdu(**common, amounts=("3.00", "2.00", "5.00"))
    c = chengdu(**common, amounts=("4.00", "2.00", "6.00"))
    cfg = statutory.configure(settings, ent, [a, b, c], kind="FUND", members=[])["periods"][0]
    cfg["fund_types"] = {
        sha256(f.content).hexdigest(): typ
        for f, typ in ((a, "NORMAL"), (b, "BACKPAY"), (c, "BACKPAY"))
    }
    statutory.wages(monkeypatch, {})
    return (actor, cycle, ent), employee, a, b, c, cfg


@pytest.mark.parametrize("first", ["TOGETHER", "NORMAL", "BACKPAY"])
def test_normal_plus_backpay_adds_once_to_both_sides(env, settings, monkeypatch, first):
    data, person, a, b, c, _ = prepare(env, settings, monkeypatch)
    actor = data[0]
    batches = {"TOGETHER": ((a, b),), "NORMAL": ((a,), (b,)), "BACKPAY": ((b,), (a,))}[first]
    for i, files in enumerate(batches):
        review = statutory.stage(data, *files, key=f"stage-{i}")
        assert review["can_confirm"], review["issues"]
        out = statutory.confirm(actor, review, key=f"confirm-{i}")
        assert statutory.confirm(actor, review, key=f"confirm-{i}") == out
        if i == 0 and first != "TOGETHER":
            assert confirmed_deductions_for_people(MONTH, [person.pk]) == {}
            partial = confirmed_deduction_context(MONTH, [person.pk])[person.pk]
            assert partial["fund_incomplete"] and "AZ" not in partial["values"]
            assert coverage.confirmed_employer_fund_for_people(MONTH, [person.pk]) == {}
            desk = coverage.workspace(actor, kind="FUND", month="2026-12", person_id=person.pk)
            assert [line["type"] for line in desk["fund_ledger"]] == [first]
            assert "FUND_MISSING" in {r["code"] for r in desk["alerts"]}
            with pytest.raises(HttpError, match="五险或公积金对账有差额"):
                require_reconciled_benefits(
                    MONTH,
                    [
                        {
                            "person_id": person.pk,
                            "columns": {"AZ": desk["fund_ledger"][0]["personal"]},
                        }
                    ],
                )
    assert confirmed_deductions_for_people(MONTH, [person.pk]) == {
        person.pk: {"AZ": Decimal("7.00")}
    }
    ctx = confirmed_deduction_context(MONTH, [person.pk])[person.pk]
    assert ctx["values"] == {"AZ": Decimal("7.00")} and set(ctx["refs"]) == {"fund", "fund_backpay"}
    assert coverage.confirmed_employer_fund_for_people(MONTH, [person.pk, 999999]) == {
        person.pk: Decimal("10.00")
    }
    assert coverage.confirmed_employer_fund_for_people(date(2027, 1, 1), [person.pk]) == {}
    assert m.PayrollStatutoryPosting.objects.filter(kind="FUND").count() == 1
    assert sorted(CoverageFundContribution.objects.values_list("contribution_type", flat=True)) == [
        "BACKPAY",
        "NORMAL",
    ]
    final = coverage.workspace(actor, kind="FUND", month="2026-12", person_id=person.pk)
    assert "FUND_MISSING" not in {r["code"] for r in final["alerts"]}
    frozen = {
        "person_id": person.pk,
        "columns": {"AZ": "7.00"},
        "cost_allocations": [{"employer_fund": "3.00"}, {"employer_fund": "7.00"}],
    }
    assert require_reconciled_benefits(MONTH, [frozen]) is None
    frozen["cost_allocations"].pop()
    with pytest.raises(HttpError, match="对账有差额"):
        require_reconciled_benefits(MONTH, [frozen])
    ledger = final["fund_ledger"]
    assert sorted((line["type"], line["personal"], line["employer"]) for line in ledger) == [
        ("BACKPAY", "2.00", "3.00"),
        ("NORMAL", "5.00", "7.00"),
    ]
    for j, source in enumerate((b, c)):
        blocked = statutory.stage(data, source, key=f"duplicate-{j}")
        assert not blocked["can_confirm"]
        with pytest.raises(HttpError):
            statutory.confirm(actor, blocked, key=f"forbidden-{j}")
    with pytest.raises(IntegrityError), transaction.atomic():
        CoverageFundContribution.objects.filter(contribution_type="BACKPAY").update(personal=0)


@pytest.mark.parametrize(
    "other_scope",
    [
        {"person_id": 12},
        {"entity_id": 22},
        {"fee_month": MONTH},
        {"salary_month": date(2027, 1, 1)},
    ],
)
def test_mapped_fund_pair_cannot_use_another_scope(monkeypatch, other_scope):
    fee = date(2027, 1, 1)
    normal = fund_read.FundPayment(MONTH, fee, 21, 11, 31, 2, Decimal(5), Decimal(7))
    backpay = fund_read.FundPayment(MONTH, fee, 21, 11, 32, 2, Decimal(2), Decimal(3), 41)
    rows = [normal, backpay._replace(**other_scope)]

    def paid(*, salary_month, person_id__in):
        return [r for r in rows if r.salary_month == salary_month and r.person_id in person_id__in]

    def required(month, *, person_ids):
        return (
            ({21: MONTH}, {(21, 11): {"NORMAL": True, "BACKPAY": True}})
            if month == fee
            else ({}, {})
        )

    monkeypatch.setattr(fund_read, "fund_payments", paid)
    monkeypatch.setattr(fund_read, "fund_requirements", required)
    assert fund_read.confirmed_employer_fund_for_people(MONTH, [11]) == {}
    rows[:] = [normal, backpay]
    assert fund_read.confirmed_employer_fund_for_people(MONTH, [11]) == {11: Decimal(10)}


def test_backpay_only_after_stop_needs_no_normal_payment(env, settings, monkeypatch):
    data, person, _, b, _, _ = prepare(env, settings, monkeypatch)
    actor = data[0]
    profile = CoverageProfile.objects.get(person=person)
    stop = write(
        actor,
        "FUND",
        "request",
        profile_id=profile.pk,
        expected_version=profile.version,
        action="STOP",
        event_on=DAY,
        fee_month="2026-12",
        reason="合成本费款月封存回执",
    )
    success(actor, "FUND", CoverageTask.objects.get(pk=stop["object_id"]))
    review = statutory.stage(data, b)
    assert review["can_confirm"], review["issues"]
    statutory.confirm(actor, review)
    assert confirmed_deductions_for_people(MONTH, [person.pk]) == {
        person.pk: {"AZ": Decimal("2.00")}
    }
    assert coverage.confirmed_employer_fund_for_people(MONTH, [person.pk]) == {
        person.pk: Decimal("3.00")
    }
    assert not confirmed_deduction_context(MONTH, [person.pk])[person.pk].get("fund_incomplete")
    desk = coverage.workspace(actor, kind="FUND", month="2026-12", person_id=person.pk)
    assert [line["type"] for line in desk["fund_ledger"]] == ["BACKPAY"]
    assert "FUND_MISSING" not in {r["code"] for r in desk["alerts"]}
    assert (
        require_reconciled_benefits(MONTH, [{"person_id": person.pk, "columns": {"AZ": "2.00"}}])
        is None
    )


def test_unknown_type_missing_receipt_and_mixed_batch_never_partially_post(
    env, settings, monkeypatch
):
    data, p, a, b, _, cfg = prepare(env, settings, monkeypatch, backpay=False)
    stage = statutory.stage(data, a, b)
    assert "fund_backpay_receipt_unconfirmed" in stage["issues"]
    with pytest.raises(HttpError):
        statutory.confirm(data[0], stage)
    assert confirmed_deductions_for_people(MONTH, [p.pk]) == {}
    cfg["fund_types"].pop(sha256(a.content).hexdigest())
    stage = statutory.stage(data, a, key="unknown")
    assert "fund_type_unconfirmed" in stage["issues"] and not stage["rows"][0]["allowed_decisions"]
    with pytest.raises(HttpError):
        statutory.confirm(data[0], stage, key="unknown-confirm")
    assert (
        not CoverageFundContribution.objects.exists()
        and not m.PayrollStatutoryFile.objects.filter(claimed=True).exists()
    )


@pytest.mark.django_db(transaction=True)
def test_racing_distinct_supplement_sources_choose_one_atomic_claim(env, settings, monkeypatch):
    data, p, _, b, c, _ = prepare(env, settings, monkeypatch)
    left = statutory.stage(data, b)
    right = statutory.stage(data, c, key="race-stage")
    assert left["can_confirm"] and right["can_confirm"]
    barrier = Barrier(2)

    def post(batch):
        close_old_connections()
        try:
            actor = type(data[0]).objects.get(pk=data[0].pk)
            barrier.wait(timeout=10)
            statutory.confirm(actor, batch, key=f"race-{batch['id']}")
            return 200
        except HttpError as exc:
            return exc.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(post, (left, right))) == [200, 409]
    assert list(CoverageFundContribution.objects.values_list("contribution_type", flat=True)) == [
        "BACKPAY"
    ]
    assert confirmed_deductions_for_people(MONTH, [p.pk]) == {}
    assert coverage.confirmed_employer_fund_for_people(MONTH, [p.pk]) == {}
