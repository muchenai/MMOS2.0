"""月薪固化版本、并发、税单和项目分摊的真实 PostgreSQL 回归。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from django.db import close_old_connections, connections
from ninja.errors import HttpError
from tests.test_monthly_salary_batch2 import MONTH, START
from tests.test_salary_closing import prep, release
from tests.test_salary_closing import prepared_case as prepared_case

from modules.hr import services as hr
from modules.iam.models import PermissionScope
from modules.payroll import models as m
from modules.payroll import services
from modules.payroll.use_cases.close_attribution import allocations, prepare_entity_context

pytest_plugins = ["tests.test_monthly_salary_trial"]
pytestmark = pytest.mark.django_db


def test_terminal_evidence_bound_to_exact_generation_even_when_sources_return(
    prepared_case, settings
):
    actor, person, _, events = prepared_case
    first = prep(actor)
    assert prep(actor)["calculation_id"] == first["calculation_id"]
    original = dict(settings.PAYROLL_MONTHLY_SOURCE_RELEASES[MONTH]["insurance"])
    release(
        settings,
        "insurance",
        {
            "version": 10,
            "rows": {str(person.pk): {"AW": "21", "AX": "5", "AY": "1", "employer_social": "65"}},
            "fee_month": MONTH,
            "mapping_ref": "syn",
        },
    )
    second = prep(actor)
    settings.PAYROLL_MONTHLY_SOURCE_RELEASES[MONTH]["insurance"] = original
    third = prep(actor)
    assert len({x["digest"] for x in [first, second, third]}) == 3
    assert first["expected_revision"] < second["expected_revision"] < third["expected_revision"]
    for name, proof, args in [
        ("stale", first, first),
        ("too-early", third, third),
        ("future", third, third),
        ("wrong-template", third, third),
        ("revoked", third, third),
    ]:
        events[name] = {
            "digest": proof["digest"],
            **{
                "too-early": {"end_time": 10000},
                "future": {"end_time": 3500000000000},
                "wrong-template": {"code": "another-template"},
                "revoked": {"reverted": True},
            }.get(name, {}),
        }
        with pytest.raises(HttpError):
            services.close_salary_month(actor, **args, approval_ref=name)
    assert not m.PayrollCloseVersion.objects.exists()
    events["fresh"] = {"digest": third["digest"]}
    services.close_salary_month(actor, **third, approval_ref="fresh")
    assert services.locked_salary_snapshot(MONTH)["rows"][0]["fee_months"] == {
        "tax": MONTH,
        "fund": MONTH,
        "social": MONTH,
    }


def test_bank_binding_and_granular_revocation_before_network(prepared_case, settings, client):
    user, person, _, events = prepared_case
    args = prep(user)
    events["ok"] = {"digest": args["digest"]}
    body = {**args, "idempotency_key": str(args["idempotency_key"]), "approval_ref": "ok"}
    path = "/api/v1/payroll/closing/lock"
    settings.PAYROLL_CLOSE_CONFIG["lock_user_ids"] = [user.pk + 1]
    assert client.post(path, body, content_type="application/json").status_code == 403
    settings.PAYROLL_CLOSE_CONFIG["lock_user_ids"] = [user.pk]
    hr.switch_person_payroll_bank_card(
        person.pk, bank_name="第二家合成银行", account_number="6222000000000024"
    )
    assert client.post(path, body, content_type="application/json").status_code == 409
    assert (
        client.post(
            path, {**body, "_proof": "not-an-http-field"}, content_type="application/json"
        ).status_code
        == 422
    )
    PermissionScope.objects.filter(permission__codename="lock_monthly_salary").delete()
    assert (
        client.post(
            path, {**body, "approval_ref": "never-fetched"}, content_type="application/json"
        ).status_code
        == 403
    )
    assert not m.PayrollCloseVersion.objects.exists()


@pytest.mark.parametrize("same_key", [True, False])
@pytest.mark.django_db(transaction=True)
def test_two_connections_cannot_duplicate_any_lock_effect(prepared_case, same_key):
    actor, _, _, events = prepared_case
    args = dict(prep(actor), approval_ref="same-terminal")
    events["same-terminal"] = {"digest": args["digest"]}
    barrier = Barrier(2)

    def run(key):
        close_old_connections()
        try:
            caller = type(actor).objects.get(pk=actor.pk)
            barrier.wait(timeout=15)
            services.close_salary_month(caller, **{**args, "idempotency_key": key})
            return 200
        except HttpError as exc:
            return exc.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(
            pool.map(
                run, [args["idempotency_key"], args["idempotency_key"] if same_key else uuid4()]
            )
        ) == ([200, 200] if same_key else [200, 409])
    assert [
        model.objects.count()
        for model in [
            m.PayrollCloseVersion,
            m.PayrollCloseRow,
            m.PayrollTrainingReservation,
            m.PayrollApprovedCost,
            m.PayslipEligibility,
        ]
    ] == [1] * 5


def test_tax_allocation_uses_actual_slips_not_salary_weights(prepared_case, settings):
    _, person, _, _ = prepared_case
    version = m.PayrollProfileVersion.objects.get(profile__person=person)
    old = version.payroll_entity_id
    version.effective_to = date(2026, 12, 10)
    version.save(update_fields=["effective_to"])
    new = m.PayrollEntity.objects.create(code="TEST-CLOSE-TAX", name="合成拆税乙")
    m.PayrollProfileVersion.objects.create(
        profile=version.profile,
        payroll_entity=new,
        version_no=2,
        effective_from=date(2026, 12, 11),
        salary_line="PROJECT",
        change_type="TRANSFER",
    )
    settings.PAYROLL_CLOSE_CONFIG["periods"][MONTH]["tax"] = {
        "basis": "PAYROLL_PROFILE",
        "switch": "EFFECTIVE_DATE_SPLIT",
        "allocation": "CONFIRMED_WORKDAY_WEIGHTS",
    }
    ctx = prepare_entity_context(START, [person.pk])
    cols = {
        "L": "21",
        "O": "21",
        "AU": "1000.00",
        "AS": "0",
        "AV": "10",
        "AW": "0",
        "AX": "0",
        "AY": "0",
        "AZ": "0",
        "J": "工资薪金",
    }
    for actual in ({}, {old: Decimal(10)}, {old: Decimal(10), new.pk: Decimal(1)}):
        with pytest.raises(HttpError, match="实际税单"):
            allocations({"columns": cols, "actual_tax_by_entity": actual}, person, START, ctx)
    result = allocations(
        {
            "columns": cols,
            "actual_tax_by_entity": {old: Decimal("17.00"), new.pk: Decimal("-7.00")},
        },
        person,
        START,
        ctx,
    )
    assert {p["entity_id"]: p["columns"]["AV"] for p in result["TAX"]} == {
        old: "17.00",
        new.pk: "-7.00",
    }
    assert sum(Decimal(p["columns"]["BB"]) for p in result["TAX"]) == Decimal("990.00")
    # 报税行不是发薪行；其中一张还可能包含以前月份的补税，不得因此否认整月非负的实际付款。
    high_tax = dict(
        columns={**cols, "AV": "600"},
        actual_tax_by_part={(old, "工资薪金"): Decimal(600), (new.pk, "工资薪金"): Decimal(0)},
    )
    split = allocations(high_tax, person, START, ctx)
    assert sum(Decimal(part["columns"]["BB"]) for part in split["BANK"]) == Decimal(400)
    assert any(Decimal(part["columns"]["BB"]) < 0 for part in split["TAX"])
