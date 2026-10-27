"""Real journal maintenance, optimistic locking and finance-only authorization."""

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from modules.annotation.use_cases.operations import cash_commands, cash_queries
from modules.iam.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture
def finance():
    return User.objects.create_superuser(username="cash-finance", password="test")


def payload(**changes):
    return {
        "business_date": "2026-10-01",
        "payer": "甲",
        "summary": "真实现金流水",
        "income": "0.00",
        "expense": "100.00",
        "is_opening": False,
        "remarks": "",
        "allocations": [{"category": "工资", "object_key": "payroll/1", "amount": "30.00"}],
        "idempotency_key": "first",
        **changes,
    }


def test_create_replay_update_and_void_preserve_versions_history_and_identity(finance):
    created = cash_commands.cash_create_entry(finance, payload())
    replay = cash_commands.cash_create_entry(finance, payload())
    assert replay["id"] == created["id"]
    assert len(replay["history"]) == 1
    assert created["version"] == 1
    allocation = created["allocations"][0]
    updated = cash_commands.cash_update_entry(
        finance,
        created["id"],
        {
            "version": 1,
            "remarks": "修改备注",
            "allocations": [{**allocation, "amount": "40.00"}],
        },
    )
    assert updated["summary"] == created["summary"]
    assert updated["allocations"][0]["id"] == allocation["id"]
    assert updated["version"] == 2
    assert updated["history"][0]["snapshot"]["remarks"] == ""
    assert cash_queries.cash_overview(finance)["expense"] == "100.00"
    voided = cash_commands.cash_void_entry(
        finance, created["id"], {"version": 2, "reason": "重复登记"}
    )
    assert voided["status"] == "VOIDED"
    assert voided["version"] == 3
    assert len(voided["history"]) == 3
    assert cash_queries.cash_overview(finance)["expense"] == "0.00"
    assert cash_queries.cash_entry(finance, created["id"])["history"][-1]["reason"] == "重复登记"


def test_stale_write_and_reused_key_with_other_payload_fail_without_changes(finance):
    created = cash_commands.cash_create_entry(finance, payload())
    cash_commands.cash_update_entry(finance, created["id"], {"version": 1, "expense": "110.00"})
    for operation in (cash_commands.cash_update_entry, cash_commands.cash_void_entry):
        with pytest.raises(HttpError) as exc:
            operation(
                finance,
                created["id"],
                {"version": 1, "reason": "旧版本"}
                if operation == cash_commands.cash_void_entry
                else {"version": 1, "remarks": "旧版本"},
            )
        assert exc.value.status_code == 409
    with pytest.raises(HttpError) as exc:
        cash_commands.cash_create_entry(finance, payload(expense="999.00"))
    assert exc.value.status_code == 409
    assert cash_queries.cash_entry(finance, created["id"])["expense"] == "110.00"


@pytest.mark.parametrize(
    "changes",
    [
        {"income": "NaN"},
        {"expense": "Infinity"},
        {"expense": "-1"},
        {"income": "1", "expense": "1"},
        {"business_date": "2026-02-30"},
        {"expense": "1.001"},
        {"income": None},
        {"allocations": [{"category": "错误", "amount": "-1.00", "object_key": "1"}]},
    ],
)
def test_commands_reject_invalid_source_values(finance, changes):
    with pytest.raises(HttpError) as exc:
        cash_commands.cash_create_entry(finance, payload(**changes))
    assert exc.value.status_code == 422
    assert cash_queries.cash_entries(finance)["total"] == 0


def test_overallocated_record_keeps_cash_but_whole_expense_is_pending(finance):
    created = cash_commands.cash_create_entry(
        finance,
        payload(
            allocations=[
                {"category": "工资", "amount": "101.00", "object_key": "1"},
            ]
        ),
    )
    assert created["allocation_status"] == "pending_check"
    assert cash_queries.cash_overview(finance)["composition"] == [
        {"category": "关联待核对", "amount": "100.00"}
    ]
    page = cash_queries.cash_entries(finance, category="关联待核对", effective_only=True)
    assert page["items"][0]["selected_category_amount"] == "100.00"


def test_pm_permissions_never_authorize_raw_journal(finance):
    created = cash_commands.cash_create_entry(finance, payload())
    pm = User.objects.create_user(username="cash-pm")
    pm.user_permissions.add(
        *Permission.objects.filter(
            codename__in=["view_project", "manage_all_projects", "view_settlement"]
        )
    )
    for read, args in (
        (cash_queries.cash_overview, ()),
        (cash_queries.cash_entries, ()),
        (cash_queries.cash_entry, (created["id"],)),
    ):
        with pytest.raises(PermissionDenied):
            read(pm, *args)
    with pytest.raises(PermissionDenied):
        cash_commands.cash_create_entry(pm, payload(idempotency_key="pm"))


def test_granular_finance_read_and_write_are_separately_granted(settings):
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="cash-reader")
    grant_operation(person, "annotation.view_cash_journal", "all")
    assert cash_queries.cash_entries(actor)["total"] == 0
    with pytest.raises(PermissionDenied):
        cash_commands.cash_create_entry(actor, payload())
    grant_operation(person, "annotation.manage_cash_journal", "all")
    entry = cash_commands.cash_create_entry(actor, payload())
    assert entry["history"][0]["actor_id"] == actor.pk


def test_unknown_allocation_identity_is_rejected(finance):
    first = cash_commands.cash_create_entry(finance, payload())
    second = cash_commands.cash_create_entry(finance, payload(idempotency_key="second"))
    with pytest.raises(HttpError) as exc:
        cash_commands.cash_update_entry(
            finance,
            first["id"],
            {
                "version": 1,
                "allocations": second["allocations"],
            },
        )
    assert exc.value.status_code == 422


def test_inactive_actor_cannot_read_or_modify_existing_entry(finance):
    created = cash_commands.cash_create_entry(finance, payload())
    User.objects.filter(pk=finance.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        cash_queries.cash_overview(finance)
    with pytest.raises(PermissionDenied):
        cash_commands.cash_void_entry(finance, created["id"], {"version": 1, "reason": "失权"})


def test_http_cash_contract_authentication_patch_and_drilldowns(client, settings):
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.iam.models import FeishuIdentity

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="cash-http")
    grant_operation(person, "annotation.view_cash_journal", "all")
    grant_operation(person, "annotation.manage_cash_journal", "all")
    base = "/api/v1/annotation-projects/"
    assert client.get(base + "cash-overview").status_code == 401
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    response = client.post(base + "cash-journal", payload(), content_type="application/json")
    assert response.status_code == 200, response.content
    entry = response.json()
    assert entry["expense"] == "100.00"
    assert entry["history"][0]["snapshot"]["allocations"][0]["amount"] == "30.00"
    response = client.patch(
        base + f"cash-journal/{entry['id']}",
        {"version": 1, "remarks": "HTTP更正"},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["payer"] == "甲"
    assert client.get(base + "cash-overview").json()["expense"] == "100.00"
    details = client.get(base + "cash-journal", {"category": "工资", "direction": "net"}).json()
    assert details["total"] == 1
    assert details["items"][0]["selected_category_amount"] == "30.00"
    assert client.get(base + "cash-overview", {"date_from": "invalid"}).status_code == 422
    assert client.get(base + "cash-journal", {"direction": "invalid"}).status_code == 422
