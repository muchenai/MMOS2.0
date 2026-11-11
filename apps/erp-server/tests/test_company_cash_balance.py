"""Company opening and balance are explicit facts, never inferred from links."""

from datetime import date

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError
from tests.test_cash_journal import legacy
from tests.test_finance_1030_cash import debts as debts
from tests.test_finance_1030_cash import finance as finance
from tests.test_finance_1030_cash import payload

from modules.annotation import services
from modules.iam.models import User

pytestmark = pytest.mark.django_db


def opening(actor, **changes):
    data = {
        "opening_date": "2026-01-01",
        "opening_amount": "1000.00",
        "reason": "银行汇总",
        "evidence_reference": "bank-2026",
        "version": 0,
        **changes,
    }
    preview = services.preview_cash_opening(actor, data)
    return services.confirm_cash_opening(
        actor,
        {
            "preview_token": preview["preview_token"],
            "idempotency_key": f"opening-{data['version']}",
        },
    )


def test_missing_opening_is_unknown_not_zero(finance):
    assert hasattr(services, "cash_balance"), "Company balance service is required"
    value = services.cash_balance(finance)
    assert value["current_balance"] is None
    assert value["readiness"] == "OPENING_UNCONFIRMED"
    assert value["version"] == 0


def test_opening_and_global_running_balances_ignore_payer_filter(finance, debts):
    assert hasattr(services, "preview_cash_opening"), "Opening preview is required"
    opening(finance)
    row = services.cash_create_entry(
        finance,
        payload(
            debts[0],
            income="200.00",
            business_date="2026-01-02",
            allocations=[{"receivable_id": debts[0].pk, "amount": "200.00"}],
        ),
    )
    legacy(
        finance,
        key="posted-expense",
        business_date=date(2026, 1, 3),
        expense="50.00",
        payer="other",
        inclusion_state="POSTED",
        source_kind="MANUAL",
    )
    value = services.cash_balance(finance, date_from="2026-01-03", date_to="2026-01-03")
    assert value["current_balance"] == "1150.00"
    assert value["period_opening"] == "1200.00"
    assert value["period_income"] == "0.00"
    assert value["period_expense"] == "50.00"
    assert value["period_closing"] == "1150.00"
    item = services.cash_entries(finance, payer="other")["items"][0]
    assert (item["balance_before"], item["balance"]) == ("1200.00", "1150.00")
    assert row["inclusion_state"] == "POSTED"


def test_pending_legacy_only_blocks_affected_dates(finance):
    assert hasattr(services, "cash_balance"), "Company balance service is required"
    opening(finance)
    legacy(finance, business_date=date(2026, 1, 3))
    result = services.cash_balance(finance, date_from="2026-01-01", date_to="2026-01-02")
    assert result["current_balance"] is None and result["pending_count"] == 1
    assert result["period_closing"] == "1000.00"
    assert result["readiness"] == "PENDING_REVIEW"


def test_preview_rejects_changed_sources_and_actor_and_replay_is_safe(finance):
    assert hasattr(services, "preview_cash_opening"), "Opening preview is required"
    proposal = {
        "opening_date": "2026-01-01",
        "opening_amount": "0.00",
        "reason": "核实为零",
        "evidence_reference": "bank-2026",
        "version": 0,
    }
    preview = services.preview_cash_opening(finance, proposal)
    legacy(finance)
    command = {"preview_token": preview["preview_token"], "idempotency_key": "confirm"}
    with pytest.raises(HttpError) as caught:
        services.confirm_cash_opening(finance, command)
    assert caught.value.status_code == 409
    preview = services.preview_cash_opening(finance, proposal)
    command["preview_token"] = preview["preview_token"]
    other = User.objects.create_superuser(username="other-opening")
    with pytest.raises(HttpError):
        services.confirm_cash_opening(other, command)
    first = services.confirm_cash_opening(finance, command)
    assert first["opening_amount"] == "0.00"
    assert services.confirm_cash_opening(finance, command)["version"] == first["version"]


def test_cash_reader_cannot_view_company_balance(finance):
    assert hasattr(services, "cash_balance"), "Company balance service is required"
    from django.contrib.auth.models import Permission

    actor = User.objects.create_user(username="ordinary-cash-reader")
    actor.user_permissions.add(*Permission.objects.filter(codename="view_cash_journal"))
    with pytest.raises(PermissionDenied):
        services.cash_balance(actor)
    legacy(finance)
    item = services.cash_entries(actor)["items"][0]
    assert item["balance"] is None and item["balance_before"] is None


def test_opening_correction_keeps_append_only_history(finance):
    from modules.annotation.models.cash_balance import CashOpeningRevision

    opening(finance)
    data = {
        "opening_date": "2026-01-01",
        "opening_amount": "900.00",
        "reason": "更正漏记",
        "evidence_reference": "bank-2",
        "version": 1,
    }
    preview = services.preview_cash_opening(finance, data)
    value = services.confirm_cash_opening(
        finance, {"preview_token": preview["preview_token"], "idempotency_key": "correction"}
    )
    assert value["opening_version"] == 2 and value["current_balance"] == "900.00"
    assert list(
        CashOpeningRevision.objects.order_by("version").values_list("opening_amount", flat=True)
    ) == [1000, 900]
    assert CashOpeningRevision.objects.get(version=2).evidence_reference == "bank-2"
    data.update(version=value["version"], reason=" ")
    with pytest.raises(HttpError):
        services.preview_cash_opening(finance, data)


def test_balance_permission_is_independent_of_journal(settings, finance):
    from finance_test_helpers import grant_finance
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation

    opening(finance)
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="balance-only")
    grant_operation(person, "annotation.view_cash_balance", "all")
    grant_finance(person, "cash_balance")
    assert services.cash_balance(actor)["current_balance"] == "1000.00"
    with pytest.raises(PermissionDenied):
        services.cash_entries(actor)


def test_partial_field_rights_hide_derived_balance(settings, finance):
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation

    opening(finance)
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="partial-balance")
    grant_operation(person, "iam.access_finance", "all")
    grant_operation(person, "annotation.view_cash_balance", "all")
    grant_operation(person, "iam.fin_cash_balance_current_balance_view", "all")
    result = services.cash_balance(actor)
    assert result["current_balance"] is None
    assert result["field_access"]["current_balance"]["read"] == "hidden"
    assert not result["can_confirm_opening"]


def test_date_before_opening_and_negative_balances_are_explicit(finance):
    opening(finance, opening_amount="0.00")
    legacy(finance, business_date=date(2026, 1, 2), inclusion_state="POSTED", expense="50.00")
    result = services.cash_balance(finance, date_from="2025-12-30", date_to="2026-01-03")
    assert result["period_opening"] is None
    assert result["period_income"] is None
    assert result["current_balance"] == "-50.00"
    assert result["period_closing"] == "-50.00"


def test_daily_trend_is_global_and_stops_exact_values_after_pending(finance):
    opening(finance)
    legacy(
        finance,
        key="posted",
        business_date=date(2026, 1, 2),
        inclusion_state="POSTED",
        expense="50.00",
    )
    legacy(finance, key="pending", business_date=date(2026, 1, 3))
    result = services.cash_balance(finance, date_from="2026-01-01", date_to="2026-01-04")
    assert [(p["date"], p["balance"]) for p in result["trend"]] == [
        ("2026-01-01", "1000.00"),
        ("2026-01-02", "950.00"),
        ("2026-01-03", None),
        ("2026-01-04", None),
    ]


def test_running_balance_queries_are_constant_for_page_size(finance):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    opening(finance)
    for i in range(20):
        legacy(
            finance,
            key=f"query-{i}",
            business_date=date(2026, 1, 2),
            inclusion_state="POSTED",
            expense="1.00",
        )
    with CaptureQueriesContext(connection) as small:
        services.cash_entries(finance, limit=1)
    with CaptureQueriesContext(connection) as large:
        page = services.cash_entries(finance, limit=20)
    assert len(large) <= len(small) + 2
    assert page["items"][0]["balance"] == "980.00"


@pytest.mark.parametrize("amount", [1.25, True, "NaN", "1.001"])
def test_opening_rejects_non_decimal_or_invalid_amount(finance, amount):
    with pytest.raises(HttpError) as caught:
        services.preview_cash_opening(
            finance,
            {
                "opening_date": "2026-01-01",
                "opening_amount": amount,
                "reason": "",
                "evidence_reference": "bank",
                "version": 0,
            },
        )
    assert caught.value.status_code == 422


def test_opening_history_readback_masks_amount_and_evidence(finance, settings):
    assert hasattr(services, "cash_opening_history"), "Opening history query is required"
    opening(finance)
    value = services.cash_opening_history(finance)
    assert value["items"][0]["opening_amount"] == "1000.00"
    assert value["items"][0]["evidence_reference"] == "bank-2026"
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="history-hidden")
    grant_operation(person, "iam.access_finance")
    grant_operation(person, "annotation.view_cash_balance")
    value = services.cash_opening_history(actor)
    assert value["items"][0]["opening_amount"] is None
    assert value["items"][0]["evidence_reference"] is None


@pytest.mark.django_db(transaction=True)
def test_concurrent_opening_confirmation_changes_book_once():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections

    from modules.annotation.models.cash_balance import CashBook, CashOpeningRevision

    actor = User.objects.create_superuser(username="opening-concurrent")
    preview = services.preview_cash_opening(
        actor,
        {
            "opening_date": "2026-01-01",
            "opening_amount": "1000.00",
            "reason": "",
            "evidence_reference": "bank",
            "version": 0,
        },
    )
    barrier = Barrier(2)

    def confirm():
        close_old_connections()
        try:
            fresh = User.objects.get(pk=actor.pk)
            barrier.wait(timeout=15)
            return services.confirm_cash_opening(
                fresh, {"preview_token": preview["preview_token"], "idempotency_key": "parallel"}
            )["version"]
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(lambda _: confirm(), range(2))) == [1, 1]
    assert CashOpeningRevision.objects.count() == 1
    assert CashBook.objects.get().version == 1


@pytest.mark.parametrize("amount", [1.25, True])
def test_http_opening_rejects_coerced_money(settings, amount):
    from django.test import Client

    from granular_helpers import create_ready_actor
    from modules.iam.models import FeishuIdentity

    actor, _person = create_ready_actor(settings, suffix="cash-http")
    actor.is_superuser = True
    actor.save(update_fields=["is_superuser"])
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    response = client.post(
        "/api/v1/annotation-projects/cash-balance/opening/preview",
        data={
            "opening_date": "2026-01-01",
            "opening_amount": amount,
            "evidence_reference": "bank",
            "version": 0,
        },
        content_type="application/json",
    )
    assert response.status_code == 422, response.content


def test_running_before_balance_requires_visible_row_money(settings):
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.iam.services import finance_field_access

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="before-partial")
    grant_operation(person, "iam.access_finance")
    grant_operation(person, "iam.fin_cash_balance_before_view")
    assert finance_field_access(actor, "cash")["balance_before"]["read"] == "hidden"


def test_audited_negative_opening_preserves_real_company_position(finance):
    result = opening(finance, opening_amount="-100.00")
    assert result["current_balance"] == "-100.00"
    assert result["opening_amount"] == "-100.00"


@pytest.mark.parametrize("window", ["default", "today", "tomorrow"])
def test_hidden_current_cannot_be_recovered_from_absolute_period_fields(settings, finance, window):
    from datetime import timedelta

    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.annotation.use_cases.operations.cash_balance import today

    opening(finance)
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix=f"absolute-period-{window}")
    for code in ("iam.access_finance", "annotation.view_cash_balance"):
        grant_operation(person, code)
    for field in (
        "opening_date",
        "opening_amount",
        "period_opening",
        "period_closing",
        "period_income",
        "period_expense",
        "trend",
        "date_from",
        "date_to",
    ):
        grant_operation(person, f"iam.fin_cash_balance_{field}_view")
    day = today()
    filters = (
        {}
        if window == "default"
        else {"date_to": day}
        if window == "today"
        else {"date_from": day + timedelta(days=1), "date_to": day + timedelta(days=1)}
    )
    result = services.cash_balance(actor, **filters)
    assert result["current_balance"] is None
    assert result["period_closing"] is None
    assert result["period_opening"] is None
    assert result["trend"] == []
    assert result["field_access"]["period_closing"]["read"] == "hidden"
    assert result["field_access"]["period_opening"]["read"] == "hidden"
    assert result["period_income"] == result["period_expense"] == "0.00"


def test_completed_opening_replay_survives_expiry_but_requires_exact_receipt_and_current_authority(
    settings, monkeypatch
):
    from django.core import signing

    from finance_test_helpers import grant_finance
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.annotation.models.cash_balance import CashOpeningRevision

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="opening-replay-expired")
    grant_finance(person, "cash_balance")
    grant_operation(person, "annotation.view_cash_balance")
    confirm_grant = grant_operation(person, "annotation.confirm_cash_opening")
    preview = services.preview_cash_opening(
        actor,
        {
            "opening_date": "2026-01-01",
            "opening_amount": "1000.00",
            "evidence_reference": "bank",
            "version": 0,
        },
    )
    command = {"preview_token": preview["preview_token"], "idempotency_key": "expired-replay"}
    first = services.confirm_cash_opening(actor, command)
    assert not first["can_correct_opening"]
    issued = signing.time.time()
    monkeypatch.setattr(signing.time, "time", lambda: issued + 1801)
    assert services.confirm_cash_opening(actor, command)["version"] == first["version"]
    with pytest.raises(HttpError):
        services.confirm_cash_opening(
            actor, {**command, "preview_token": command["preview_token"] + "x"}
        )
    with pytest.raises(HttpError):
        services.confirm_cash_opening(
            actor, {**command, "idempotency_key": "not-the-completed-receipt"}
        )
    from modules.annotation.use_cases.operations.cash_balance import SALT

    altered_proposal = signing.loads(command["preview_token"], salt=SALT)
    altered_proposal["proposal"]["opening_amount"] = "999.00"
    with pytest.raises(HttpError) as conflict:
        services.confirm_cash_opening(
            actor,
            {**command, "preview_token": signing.dumps(altered_proposal, salt=SALT, compress=True)},
        )
    assert conflict.value.status_code == 409
    confirm_grant.delete()
    with pytest.raises(PermissionDenied):
        services.confirm_cash_opening(actor, command)
    assert CashOpeningRevision.objects.count() == 1


def test_expired_unexecuted_opening_preview_never_creates_revision(finance, monkeypatch):
    from django.core import signing

    from modules.annotation.models.cash_balance import CashOpeningRevision

    preview = services.preview_cash_opening(
        finance,
        {
            "opening_date": "2026-01-01",
            "opening_amount": "1000.00",
            "evidence_reference": "bank",
            "version": 0,
        },
    )
    issued = signing.time.time()
    monkeypatch.setattr(signing.time, "time", lambda: issued + 1801)
    with pytest.raises(HttpError) as caught:
        services.confirm_cash_opening(
            finance,
            {"preview_token": preview["preview_token"], "idempotency_key": "never-executed"},
        )
    assert caught.value.status_code == 409
    assert not CashOpeningRevision.objects.exists()
