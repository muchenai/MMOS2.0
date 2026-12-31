from datetime import date

import pytest
from ninja.errors import HttpError
from tests.test_cash_journal import legacy
from tests.test_company_cash_balance import opening
from tests.test_finance_1030_cash import debts as debts
from tests.test_finance_1030_cash import default_cash_account, payload
from tests.test_finance_1030_cash import finance as finance
from tests.test_finance_approval_records import config as config
from tests.test_finance_approval_records import configure as configure
from tests.test_finance_payment_targets import record

from modules.annotation import services
from modules.annotation.models.cash_balance import CashBook
from modules.annotation.models.cash_journal import CashJournalAllocation, CashJournalEntry
from modules.annotation.models.settlement import ReceiptAllocation, SettlementReceipt
from modules.integration import services as integration_services

pytestmark = pytest.mark.django_db


def reconcile_account(actor, data):
    account = default_cash_account()
    return services.bank_reconcile(actor, account.pk, {**data, "version": account.version})


def miscellaneous(**changes):
    if "bank_account_id" not in changes:
        changes["bank_account_id"] = default_cash_account().pk
    return dict(
        business_date="2026-01-02",
        payer="bank",
        summary="fee",
        expense="50.00",
        purpose="BANK_FEE",
        evidence_reference="statement-1",
        idempotency_key="fee-1",
        **changes,
    )


def test_miscellaneous_and_idempotency(finance):
    opening(finance)
    data = miscellaneous()
    row = services.cash_create_entry(finance, data)
    assert row["purpose"] == "BANK_FEE"
    assert services.cash_create_entry(finance, data)["id"] == row["id"]
    assert services.cash_balance(finance)["current_balance"] == "950.00"


def test_missing_evidence_rejected(finance):
    data = miscellaneous()
    data["evidence_reference"] = ""
    with pytest.raises(HttpError):
        services.cash_create_entry(finance, data)


def test_actual_refund_and_overdraw(finance):
    row = services.cash_create_entry(finance, miscellaneous())
    command = dict(
        version=row["version"],
        bank_account_id=default_cash_account().pk,
        kind="REFUND",
        business_date=date(2026, 1, 3),
        amount="20.00",
        summary="returned fee",
        reason="bank returned fee",
        evidence_reference="bank-2",
        idempotency_key="refund-1",
    )
    refund = services.cash_refund_entry(finance, row["id"], command)
    assert refund["income"] == "20.00"
    assert services.cash_refund_entry(finance, row["id"], command)["id"] == refund["id"]
    command.update(amount="40.00", idempotency_key="refund-2")
    count = CashJournalEntry.objects.count()
    with pytest.raises(HttpError, match="超过原流水剩余可退金额") as overdraw:
        services.cash_refund_entry(finance, row["id"], command)
    assert overdraw.value.status_code == 409
    assert CashJournalEntry.objects.count() == count
    assert CashJournalEntry.objects.get(pk=row["id"]).expense == 50


def test_correction_preserves_fact(finance):
    opening(finance)
    row = services.cash_create_entry(finance, miscellaneous())
    services.cash_correct_entry(
        finance,
        row["id"],
        dict(version=1, reason="incorrect", evidence_reference="bank", idempotency_key="correct-1"),
    )
    old = CashJournalEntry.objects.get(pk=row["id"])
    assert old.expense == 50 and old.status == "VOIDED"
    assert services.cash_balance(finance)["current_balance"] == "1000.00"


@pytest.mark.django_db(transaction=True)
def test_running_balance_does_not_double_count_a_concurrent_dated_replacement(finance):
    from concurrent.futures import ThreadPoolExecutor

    from django.db import close_old_connections, connection

    opening(finance)
    original = services.cash_create_entry(finance, miscellaneous())
    for day in ("2026-01-03", "2026-01-05"):
        services.cash_create_entry(
            finance,
            {
                **miscellaneous(),
                "business_date": day,
                "payer": "visible",
                "expense": "1.00",
                "idempotency_key": day,
            },
        )

    def correct():
        close_old_connections()
        try:
            actor = type(finance).objects.get(pk=finance.pk)
            services.cash_correct_entry(
                actor,
                original["id"],
                dict(
                    version=original["version"],
                    reason="incorrect date",
                    evidence_reference="bank",
                    idempotency_key="move-date",
                    replacement={
                        **miscellaneous(),
                        "business_date": "2026-01-04",
                        "idempotency_key": "new-date",
                    },
                ),
            )
        finally:
            connection.close()

    corrected = False
    with ThreadPoolExecutor(max_workers=1) as executor:

        def correct_after_aggregate(execute, sql, params, many, context):
            nonlocal corrected
            result = execute(sql, params, many, context)
            if not corrected and 'AS "net"' in sql and "GROUP BY" in sql:
                corrected = True
                executor.submit(correct).result(timeout=20)
            return result

        with connection.execute_wrapper(correct_after_aggregate):
            page = services.cash_entries(finance, payer="visible")
    assert corrected
    closing = next(row for row in page["items"] if row["business_date"] == "2026-01-05")
    # Moving the same expense inside the window cannot change the last day's balance.
    assert closing["balance"] == "948.00"


def test_reconcile_does_not_write_cash(finance):
    opening(finance)
    count = CashJournalEntry.objects.count()
    result = reconcile_account(
        finance,
        dict(
            as_of_date="2026-01-02",
            actual_balance="999.00",
            reason="counted",
            evidence_reference="bank",
            idempotency_key="reconcile-1",
        ),
    )
    assert result["difference"] == "-1.00"
    assert CashJournalEntry.objects.count() == count


def test_reference_dedupe_is_scoped_not_date_amount(finance):
    data = miscellaneous()
    data.update(transaction_reference="T1", reference_scope="bank-1")
    services.cash_create_entry(finance, data)
    data["idempotency_key"] = "different"
    with pytest.raises(HttpError):
        services.cash_create_entry(finance, data)
    data["reference_scope"] = "bank-2"
    services.cash_create_entry(finance, data)
    assert CashJournalEntry.objects.count() == 2


@pytest.mark.parametrize(
    "change",
    [
        {"currency": "USD"},
        {"income": "1.00"},
        {"transaction_reference": "orphan"},
        {"purpose": "INTERNAL_TRANSFER"},
        {"expense": 1.2},
        {"business_date": "2099-01-01"},
    ],
)
def test_invalid_cash_facts(finance, change):
    data = miscellaneous()
    data.update(change)
    with pytest.raises(HttpError):
        services.cash_create_entry(finance, data)
    assert not CashJournalEntry.objects.exists()


def test_split_receipt_correction_releases_every_allocation(finance, debts):
    first, second = debts
    duplicate = dict(receivable_id=second.pk, amount="1000.00")
    with pytest.raises(HttpError, match="重复选择") as error:
        services.cash_create_entry(finance, payload(first, allocations=[duplicate, duplicate]))
    assert error.value.status_code == 422
    assert not CashJournalEntry.objects.exists()

    row = services.cash_create_entry(finance, payload(first))
    for amount in ("3000.00", "1000.00"):
        row = services.cash_append_allocations(
            finance,
            row["id"],
            dict(
                version=row["version"],
                idempotency_key=f"append-{amount}",
                allocations=[dict(receivable_id=second.pk, amount=amount)],
            ),
        )
    assert row["version"] == 3 and row["can_correct"]
    correction = dict(
        version=3, reason="认款错误", evidence_reference="bank", idempotency_key="correct-split"
    )
    result = services.cash_correct_entry(finance, row["id"], correction)
    assert result["status"] == "VOIDED"
    assert result["allocations"] == row["allocations"]
    assert SettlementReceipt.objects.filter(status="REVERSED").count() == 2
    assert ReceiptAllocation.objects.filter(status="REVERSED").count() == 3
    targets = services.cash_targets(finance, direction="income")["items"]
    assert {item["id"]: item["available_amount"] for item in targets} == {
        first.pk: "6000.00",
        second.pk: "4000.00",
    }


def test_atomic_linked_correction_and_replacement(finance, debts):
    row = services.cash_create_entry(
        finance,
        payload(
            debts[0],
            income="200.00",
            allocations=[{"receivable_id": debts[0].pk, "amount": "200.00"}],
        ),
    )
    correction = dict(
        version=1,
        reason="wrong amount",
        evidence_reference="statement",
        idempotency_key="replace",
        replacement=payload(
            debts[0],
            income="150.00",
            allocations=[{"receivable_id": debts[0].pk, "amount": "150.00"}],
            idempotency_key="replacement",
        ),
    )
    services.cash_correct_entry(finance, row["id"], correction)
    assert SettlementReceipt.objects.get(cash_entry_id=row["id"]).status == "REVERSED"
    assert ReceiptAllocation.objects.filter(status="POSTED").get().amount == 150
    assert services.cash_overview(finance)["income"] == "150.00"
    assert services.cash_correct_entry(finance, row["id"], correction)["status"] == "VOIDED"
    assert CashJournalEntry.objects.count() == 2
    history = services.cash_entries(finance)
    assert history["total"] == 2
    original = next(item for item in history["items"] if item["id"] == row["id"])
    assert original["status"] == "VOIDED" and original["allocated_amount"] == "200.00"
    posted = services.cash_entries(finance, inclusion_state="POSTED", limit=1)
    assert posted["total"] == 1
    assert posted["items"][0]["income"] == "150.00"


def test_failed_replacement_rolls_back_every_projection(finance, debts):
    row = services.cash_create_entry(
        finance,
        payload(
            debts[0],
            income="200.00",
            allocations=[{"receivable_id": debts[0].pk, "amount": "200.00"}],
        ),
    )
    revision = CashBook.objects.get().version
    command = dict(
        version=1,
        reason="wrong",
        evidence_reference="statement",
        idempotency_key="replace",
        replacement=payload(
            debts[0],
            income="7000.00",
            allocations=[{"receivable_id": debts[0].pk, "amount": "7000.00"}],
            idempotency_key="replacement",
        ),
    )
    with pytest.raises(HttpError):
        services.cash_correct_entry(finance, row["id"], command)
    assert CashJournalEntry.objects.get(pk=row["id"]).status == "ACTIVE"
    assert SettlementReceipt.objects.get(cash_entry_id=row["id"]).status == "POSTED"
    assert ReceiptAllocation.objects.get().status == "POSTED"
    assert CashBook.objects.get().version == revision


def test_history_review_staleness_replay_and_exclusion(finance):
    opening(finance)
    old = legacy(finance, business_date=date(2026, 1, 2))
    preview = services.preview_cash_history(
        finance,
        old.pk,
        dict(version=1, decision="EXCLUDED", reason="duplicate legacy", evidence_reference="bank"),
    )
    services.cash_create_entry(finance, miscellaneous())
    with pytest.raises(HttpError):
        services.confirm_cash_history(
            finance, old.pk, dict(preview_token=preview["preview_token"], idempotency_key="review")
        )
    preview = services.preview_cash_history(
        finance,
        old.pk,
        dict(version=1, decision="EXCLUDED", reason="duplicate legacy", evidence_reference="bank"),
    )
    command = dict(preview_token=preview["preview_token"], idempotency_key="review")
    services.confirm_cash_history(finance, old.pk, command)
    services.confirm_cash_history(finance, old.pk, command)
    assert services.cash_balance(finance)["current_balance"] == "950.00"
    assert old.revisions.count() == 1
    assert any(x["reason"] == "excluded" for x in services.cash_overview(finance)["exclusions"])


def test_reconciliation_stale_and_no_pending_confirmation(finance):
    data = dict(
        as_of_date="2026-01-02",
        actual_balance="1000",
        reason="count",
        evidence_reference="bank",
        idempotency_key="reconcile",
    )
    account = default_cash_account()
    account.opening_date = account.opening_amount = None
    account.save()
    with pytest.raises(HttpError):
        reconcile_account(finance, data)
    opening(finance)
    first = reconcile_account(finance, data)
    assert first["difference"] == "0.00"
    services.cash_create_entry(finance, miscellaneous())
    assert (
        services.bank_reconciliations(finance, default_cash_account().pk)["items"][0]["is_stale"]
        is True
    )
    assert reconcile_account(finance, data)["id"] == first["id"]
    legacy(finance, business_date=date(2026, 1, 2), bank_account=default_cash_account())
    data["idempotency_key"] = "new"
    with pytest.raises(HttpError):
        reconcile_account(finance, data)


def test_loan_return_preserves_original_cash(finance):
    data = miscellaneous()
    data.update(purpose="EMPLOYEE_LOAN", expense="100.00")
    original = services.cash_create_entry(finance, data)
    command = dict(
        version=1,
        bank_account_id=default_cash_account().pk,
        kind="LOAN_REPAYMENT",
        business_date="2026-01-03",
        amount="40.00",
        summary="repayment",
        reason="cash returned",
        evidence_reference="bank",
        idempotency_key="repay",
    )
    returned = services.cash_refund_entry(finance, original["id"], command)
    assert returned["original_entry_id"] == original["id"]
    assert CashJournalEntry.objects.get(pk=original["id"]).expense == 100
    assert services.cash_overview(finance)["net"] == "-60.00"
    command.update(kind="REFUND", idempotency_key="wrong-kind")
    with pytest.raises(HttpError):
        services.cash_refund_entry(finance, original["id"], command)


def test_project_actual_partial_payment_and_refund_split_no_duplicate_cost(config, finance, debts):
    first = record(config, "PROJECT_PAYMENT", project=debts[0].project, project_match="MATCHED")
    second = record(config, "CORPORATE_PAYMENT")
    data = dict(
        business_date="2026-01-02",
        payer="supplier",
        summary="actual",
        bank_account_id=default_cash_account().pk,
        expense="80.00",
        idempotency_key="multi",
        allocations=[
            dict(finance_approval_id=first.pk, amount="50.00"),
            dict(finance_approval_id=second.pk, amount="30.00"),
        ],
    )
    row = services.cash_create_entry(finance, data)
    assert integration_services.finance_payment_target(finance, first.pk)["paid_amount"] == "50.00"
    command = dict(
        version=1,
        bank_account_id=default_cash_account().pk,
        kind="REFUND",
        business_date="2026-01-03",
        amount="20.00",
        summary="return",
        reason="returned",
        evidence_reference="bank",
        idempotency_key="refund",
    )
    with pytest.raises(HttpError):
        services.cash_refund_entry(finance, row["id"], command)
    line = CashJournalAllocation.objects.get(entry_id=row["id"], finance_approval=first)
    command["return_allocations"] = [dict(original_allocation_id=str(line.pk), amount="20.00")]
    returned = services.cash_refund_entry(finance, row["id"], command)
    assert returned["income"] == "20.00"
    assert CashJournalAllocation.objects.get(entry_id=returned["id"]).return_of_id == line.pk
    assert integration_services.finance_payment_target(finance, first.pk)["paid_amount"] == "50.00"
    assert (
        integration_services.finance_payment_target(finance, first.pk)["unpaid_amount"] == "70.00"
    )
    first.refresh_from_db()
    assert first.approved_amount == 100
    services.cash_correct_entry(
        finance,
        returned["id"],
        dict(
            version=1,
            reason="wrong return",
            evidence_reference="bank",
            idempotency_key="return-correction",
        ),
    )
    command.update(idempotency_key="new-return")
    assert services.cash_refund_entry(finance, row["id"], command)["income"] == "20.00"


@pytest.mark.parametrize(
    "kind,extra",
    [("PROJECT_PAYMENT", "70.00"), ("CORPORATE_PAYMENT", "60.00"), ("EXPENSE_CLAIM", "70.00")],
)
def test_refund_correction_requires_releasing_reused_quota(config, finance, debts, kind, extra):
    project = (
        dict(project=debts[0].project, project_match="MATCHED") if kind == "PROJECT_PAYMENT" else {}
    )
    approval = record(config, kind, **project)
    account = default_cash_account().pk

    def pay(key, date, amount, allocated):
        return services.cash_create_entry(
            finance,
            dict(
                bank_account_id=account,
                business_date=date,
                payer="supplier",
                summary="actual",
                expense=amount,
                idempotency_key=key,
                allocations=[dict(finance_approval_id=approval.pk, amount=allocated)],
            ),
        )

    # Two separate allocations for the same approval must be restored together.
    split = kind == "CORPORATE_PAYMENT"
    original = pay("original", "2026-01-02", "50.00", "30.00" if split else "50.00")
    if split:
        original = services.cash_append_allocations(
            finance,
            original["id"],
            dict(
                version=original["version"],
                idempotency_key="append",
                allocations=[dict(finance_approval_id=approval.pk, amount="20.00")],
            ),
        )
    refund = services.cash_refund_entry(
        finance,
        original["id"],
        dict(
            version=original["version"],
            bank_account_id=account,
            kind="REFUND",
            business_date="2026-01-03",
            amount="20.00",
            summary="returned",
            reason="actual",
            evidence_reference="bank",
            idempotency_key="refund",
            return_allocations=[
                dict(original_allocation_id=line["id"], amount="10.00" if split else "20.00")
                for line in original["allocations"]
            ],
        ),
    )
    assert refund["can_correct"]
    assert (
        integration_services.finance_payment_target(finance, approval.pk)["unpaid_amount"]
        == "70.00"
    )
    later = pay("later", "2026-01-04", extra, extra)
    before = integration_services.finance_payment_target(finance, approval.pk)
    book_version = CashBook.objects.get().version
    correction = dict(
        version=refund["version"],
        reason="误记退款",
        evidence_reference="bank",
        idempotency_key="fix",
    )
    with pytest.raises(HttpError, match="请先.*付款") as error:
        services.cash_correct_entry(finance, refund["id"], correction)
    assert error.value.status_code == 409
    unchanged = services.cash_entry(finance, refund["id"])
    assert unchanged["status"] == "ACTIVE" and not unchanged["can_correct"]
    assert unchanged["version"] == refund["version"]
    assert CashBook.objects.get().version == book_version
    assert integration_services.finance_payment_target(finance, approval.pk) == before

    services.cash_change_allocation(
        finance,
        later["id"],
        later["allocations"][0]["id"],
        dict(
            version=later["version"],
            idempotency_key="reduce",
            finance_approval_id=approval.pk,
            amount="50.00",
            reason="更正后续付款",
        ),
    )
    assert services.cash_entry(finance, refund["id"])["can_correct"]
    for _ in range(2):
        assert services.cash_correct_entry(finance, refund["id"], correction)["status"] == "VOIDED"
    target = integration_services.finance_payment_target(finance, approval.pk)
    assert target["payment_status"] == "PAID" and target["paid_amount"] == "100.00"


def test_project_payment_rejects_unknown_or_excess(config, finance):
    source = record(config, "PROJECT_PAYMENT", conclusion="PENDING")
    data = dict(
        business_date="2026-01-02",
        payer="supplier",
        summary="actual",
        expense="101.00",
        idempotency_key="project",
        allocations=[dict(finance_approval_id=source.pk, amount="101.00")],
    )
    with pytest.raises(HttpError):
        services.cash_create_entry(finance, data)
    source.conclusion = "APPROVED"
    source.save()
    with pytest.raises(HttpError):
        services.cash_create_entry(finance, data)
    assert not CashJournalEntry.objects.exists()


def test_create_only_permissions_and_sensitive_history_fields(settings, finance):
    from django.core.exceptions import PermissionDenied

    from finance_test_helpers import grant_finance
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="cash-create-only")
    grant_finance(person, "cash", "bank")
    for code in ("annotation.view_cash_journal", "annotation.create_cash_entry"):
        grant_operation(person, code)
    row = services.cash_create_entry(actor, miscellaneous())
    assert row["purpose"] == "BANK_FEE"
    with pytest.raises(PermissionDenied):
        services.cash_append_allocations(
            actor,
            row["id"],
            dict(
                version=1,
                idempotency_key="allocate",
                allocations=[dict(finance_approval_id=1, amount="1")],
            ),
        )
    with pytest.raises(PermissionDenied):
        services.cash_correct_entry(
            actor,
            row["id"],
            dict(version=1, reason="wrong", evidence_reference="bank", idempotency_key="correct"),
        )
    old = legacy(finance, business_date=date(2026, 1, 2))
    other, other_person = create_ready_actor(settings, suffix="cash-review-hidden")
    for code in (
        "iam.access_finance",
        "annotation.view_cash_journal",
        "annotation.review_cash_history",
        "iam.fin_cash_reason_view",
        "iam.fin_cash_reason_edit",
        "iam.fin_cash_evidence_reference_view",
        "iam.fin_cash_evidence_reference_edit",
    ):
        grant_operation(other_person, code)
    with pytest.raises(PermissionDenied):
        services.preview_cash_history(
            other,
            old.pk,
            dict(version=1, decision="POSTED", reason="verified", evidence_reference="bank"),
        )


@pytest.mark.django_db(transaction=True)
def test_concurrent_same_key_actual_cash(finance):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connections

    from modules.iam.models import User

    barrier = Barrier(2)

    def create(_):
        close_old_connections()
        try:
            actor = User.objects.get(pk=finance.pk)
            barrier.wait(timeout=10)
            return services.cash_create_entry(actor, miscellaneous())["id"]
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(create, range(2)))
    assert results[0] == results[1]
    assert CashJournalEntry.objects.count() == 1
    assert CashBook.objects.get().version == 1


def test_http_commands_and_reconciliation_outputs(settings):
    from django.test import Client

    from granular_helpers import create_ready_actor
    from modules.iam.models import FeishuIdentity

    actor, _person = create_ready_actor(settings, suffix="adjustment-http")
    actor.is_superuser = True
    actor.save(update_fields=["is_superuser"])
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    base = "/api/v1/annotation-projects/"

    def post(path, data):
        response = client.post(base + path, data=data, content_type="application/json")
        assert response.status_code == 200, response.content
        return response.json()

    opening(actor)
    row = post("cash-journal", miscellaneous())
    assert row["can_correct"] and row["can_refund"]
    refund = post(
        f"cash-journal/{row['id']}/refund",
        dict(
            version=1,
            bank_account_id=default_cash_account().pk,
            kind="REFUND",
            business_date="2026-01-03",
            amount="10.00",
            reason="returned",
            summary="fee returned",
            evidence_reference="bank",
            idempotency_key="http-refund",
        ),
    )
    assert refund["income"] == "10.00"
    reconciled = post(
        f"bank-accounts/{default_cash_account().pk}/reconciliations",
        dict(
            version=default_cash_account().version,
            as_of_date="2026-01-03",
            actual_balance="960.00",
            reason="counted",
            evidence_reference="bank",
            idempotency_key="http-reconcile",
        ),
    )
    assert reconciled["difference"] == "0.00"
    assert (
        client.get(base + f"bank-accounts/{default_cash_account().pk}/reconciliations").json()[
            "items"
        ][0]["id"]
        == reconciled["id"]
    )
    old = legacy(actor, business_date=date(2026, 1, 2))
    preview = post(
        f"cash-journal/{old.pk}/review/preview",
        dict(version=1, decision="EXCLUDED", reason="duplicate", evidence_reference="bank"),
    )
    assert "field_access" in preview
    reviewed = post(
        f"cash-journal/{old.pk}/review/confirm",
        dict(preview_token=preview["preview_token"], idempotency_key="http-review"),
    )
    assert reviewed["inclusion_state"] == "EXCLUDED"


def test_reconciliation_aliases_do_not_leak_hidden_current_balance(finance, settings):
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.annotation.models.cash_balance import CashReconciliation

    CashReconciliation.objects.create(
        as_of_date=date(2026, 1, 2),
        actual_balance="999",
        system_balance="1000",
        difference="-1",
        book_version=0,
        reason="旧证据",
        evidence_reference="bank",
        actor=finance,
        idempotency_key="history",
        request_hash="history",
    )
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="reconcile-hidden")
    for code in (
        "iam.access_finance",
        "annotation.view_cash_balance",
        "iam.fin_cash_balance_actual_balance_view",
        "iam.fin_cash_balance_system_balance_view",
        "iam.fin_cash_balance_difference_view",
    ):
        grant_operation(person, code)
    row = services.cash_reconciliations(actor)["items"][0]
    assert row["actual_balance"] == "999.00"
    assert row["system_balance"] is None and row["difference"] is None


def test_multi_loan_repayment_requires_correct_split(config, finance):
    first = record(config, "LOAN_REQUEST")
    second = record(config, "LOAN_REQUEST", source_instance_code="loan-two")
    original = services.cash_create_entry(
        finance,
        dict(
            bank_account_id=default_cash_account().pk,
            business_date="2026-01-02",
            payer="employees",
            summary="two actual loans",
            expense="100.00",
            idempotency_key="loans",
            allocations=[
                dict(finance_approval_id=first.pk, amount="60"),
                dict(finance_approval_id=second.pk, amount="40"),
            ],
        ),
    )
    data = dict(
        version=1,
        bank_account_id=default_cash_account().pk,
        kind="LOAN_REPAYMENT",
        business_date="2026-01-03",
        amount="30",
        summary="return",
        reason="actual",
        evidence_reference="bank",
        idempotency_key="loans-return",
    )
    with pytest.raises(HttpError):
        services.cash_refund_entry(finance, original["id"], data)
    line = CashJournalAllocation.objects.get(entry_id=original["id"], finance_approval=second)
    data["return_allocations"] = [dict(original_allocation_id=str(line.pk), amount="30")]
    services.cash_refund_entry(finance, original["id"], data)
    assert integration_services.finance_payment_target(finance, second.pk)["paid_amount"] == "40.00"
    data["kind"] = "REFUND"
    data["idempotency_key"] = "wrong-kind"
    with pytest.raises(HttpError):
        services.cash_refund_entry(finance, original["id"], data)


@pytest.mark.django_db(transaction=True)
def test_concurrent_returns_never_exceed_original(finance):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connections

    from modules.iam.models import User

    original = services.cash_create_entry(finance, miscellaneous())
    barrier = Barrier(2)

    def refund(index):
        close_old_connections()
        try:
            actor = User.objects.get(pk=finance.pk)
            barrier.wait(timeout=10)
            try:
                return services.cash_refund_entry(
                    actor,
                    original["id"],
                    dict(
                        version=1,
                        bank_account_id=default_cash_account().pk,
                        kind="REFUND",
                        business_date="2026-01-03",
                        amount="40",
                        summary="return",
                        reason="actual",
                        evidence_reference="bank",
                        idempotency_key=f"concurrent-{index}",
                    ),
                )["id"]
            except HttpError as exc:
                return exc.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(refund, range(2)))
    assert results.count(409) == 1
    assert CashJournalEntry.objects.filter(original_entry_id=original["id"]).count() == 1


def test_shared_cash_correction_requires_all_source_projects(finance, debts, settings):
    from django.core.exceptions import PermissionDenied
    from django.http import Http404

    from finance_test_helpers import grant_finance
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation

    row = services.cash_create_entry(
        finance,
        payload(
            debts[0],
            income="200",
            allocations=[dict(receivable_id=debt.pk, amount="100") for debt in debts],
        ),
    )
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="partial-correct")
    debts[0].project.pm = person
    debts[0].project.save(update_fields=["pm"])
    grant_finance(person, "cash", "invoice", "receipt", "receivable")
    grant_operation(person, "annotation.view_project", "self")
    for code in ("view_cash_journal", "allocate_cash_entry", "correct_cash_entry"):
        grant_operation(person, "annotation." + code)
    # Ledger permissions no longer intersect 查看项目 (FIN-019): the second source project is
    # out of reach because the settlement scope itself is limited to the actor's project.
    for code in (
        "view_settlement_invoice",
        "view_settlement_receivable",
        "view_settlement_receipt",
        "create_settlement_receipt",
        "allocate_settlement_receipt",
        "reverse_settlement_receipt",
        "reverse_settlement_allocation",
    ):
        grant_operation(person, "annotation." + code, "self")
    with pytest.raises((PermissionDenied, Http404)):
        services.cash_correct_entry(
            actor,
            row["id"],
            dict(
                version=1,
                reason="wrong",
                evidence_reference="bank",
                idempotency_key="partial-correct",
            ),
        )
    assert CashJournalEntry.objects.get(pk=row["id"]).status == "ACTIVE"
    assert SettlementReceipt.objects.filter(cash_entry_id=row["id"], status="POSTED").count() == 2


def test_pending_filter_and_actor_name(finance):
    finance.first_name = "财务姓名"
    finance.save(update_fields=["first_name"])
    old = legacy(finance, business_date=date(2026, 1, 2))
    services.cash_create_entry(finance, miscellaneous())
    rows = services.cash_entries(finance, inclusion_state="PENDING_REVIEW")
    assert [row["id"] for row in rows["items"]] == [old.pk]
    assert rows["items"][0]["recorded_actor_name"] == "财务姓名"


def test_posted_filter_requires_readable_entry_status(settings):
    from django.core.exceptions import PermissionDenied

    from finance_test_helpers import grant_finance
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.iam.models import PermissionScope

    activate_granular_permissions()
    reader, person = create_ready_actor(settings, suffix="posted-status")
    grant_finance(person, "cash")
    grant_operation(person, "annotation.view_cash_journal", "all")
    PermissionScope.objects.filter(
        person=person, permission__codename="fin_cash_status_view"
    ).delete()
    with pytest.raises(PermissionDenied):
        services.cash_entries(reader, inclusion_state="POSTED")
    assert services.cash_entries(reader, inclusion_state="PENDING_REVIEW")["total"] == 0


def test_correction_reuses_external_identity_but_not_existing_cash(finance):
    data = miscellaneous()
    data.update(reference_scope="bank", transaction_reference="T1")
    original = services.cash_create_entry(finance, data)
    replacement = {**data, "expense": "40.00", "idempotency_key": "replacement"}
    result = services.cash_correct_entry(
        finance,
        original["id"],
        dict(
            version=1,
            reason="wrong amount",
            evidence_reference="bank",
            idempotency_key="correct-reference",
            replacement=replacement,
        ),
    )
    assert result["replacement_entry_id"] != original["id"]
    assert (
        CashJournalEntry.objects.filter(reference_scope="bank", transaction_reference="T1").count()
        == 2
    )
    assert (
        CashJournalEntry.objects.filter(
            status="ACTIVE", reference_scope="bank", transaction_reference="T1"
        ).count()
        == 1
    )
    second = services.cash_create_entry(finance, {**miscellaneous(), "idempotency_key": "second"})
    with pytest.raises(HttpError):
        services.cash_correct_entry(
            finance,
            second["id"],
            dict(
                version=1,
                reason="wrong",
                evidence_reference="bank",
                idempotency_key="cannot-reuse",
                replacement=replacement,
            ),
        )
    assert CashJournalEntry.objects.get(pk=second["id"]).status == "ACTIVE"


def test_correction_inherits_omitted_transaction_reference(finance):
    data = miscellaneous()
    data.update(reference_scope="bank", transaction_reference="T2")
    original = services.cash_create_entry(finance, data)
    replacement = {
        **miscellaneous(),
        "expense": "45.00",
        "idempotency_key": "inherited-replacement",
    }
    result = services.cash_correct_entry(
        finance,
        original["id"],
        dict(
            version=1,
            reason="wrong amount",
            evidence_reference="bank",
            idempotency_key="inherit-reference",
            replacement=replacement,
        ),
    )
    saved = CashJournalEntry.objects.get(pk=result["replacement_entry_id"])
    assert (saved.reference_scope, saved.transaction_reference) == ("bank", "T2")


def test_unallocated_income_refund_preserves_invoice_projection(finance, debts):
    original = services.cash_create_entry(
        finance,
        payload(debts[0], income="100", allocations=[dict(receivable_id=debts[0].pk, amount="80")]),
    )
    assert original["can_refund"] and original["refundable_amount"] == "20.00"
    command = dict(
        version=1,
        bank_account_id=default_cash_account().pk,
        kind="REFUND",
        business_date=original["business_date"],
        amount="20",
        summary="unused income returned",
        reason="actual",
        evidence_reference="bank",
        idempotency_key="unused-return",
    )
    returned = services.cash_refund_entry(finance, original["id"], command)
    assert returned["expense"] == "20.00"
    assert SettlementReceipt.objects.get(cash_entry_id=original["id"]).amount == 80
    assert ReceiptAllocation.objects.get().amount == 80
    assert services.cash_overview(finance)["net"] == "80.00"
    command["idempotency_key"] = "over-return"
    command["amount"] = "1"
    with pytest.raises(HttpError):
        services.cash_refund_entry(finance, original["id"], command)


def test_refunded_income_cannot_be_allocated_again(finance, debts):
    original = services.cash_create_entry(
        finance,
        payload(debts[0], income="100", allocations=[dict(receivable_id=debts[0].pk, amount="80")]),
    )
    refund = services.cash_refund_entry(
        finance,
        original["id"],
        dict(
            version=1,
            bank_account_id=default_cash_account().pk,
            kind="REFUND",
            business_date=original["business_date"],
            amount="20",
            summary="returned",
            reason="actual",
            evidence_reference="bank",
            idempotency_key="capacity-return",
        ),
    )
    assert services.cash_entry(finance, original["id"])["unallocated_amount"] == "0.00"
    assert services.cash_entries(finance)["items"][-1]["unallocated_amount"] == "0.00"
    with pytest.raises(HttpError):
        services.cash_append_allocations(
            finance,
            original["id"],
            dict(
                version=1,
                idempotency_key="cannot-reallocate",
                allocations=[dict(receivable_id=debts[0].pk, amount="20")],
            ),
        )
    assert SettlementReceipt.objects.get(cash_entry_id=original["id"]).amount == 80
    services.cash_correct_entry(
        finance,
        refund["id"],
        dict(
            version=1,
            reason="not received",
            evidence_reference="bank",
            idempotency_key="void-capacity-return",
        ),
    )
    assert services.cash_entry(finance, original["id"])["unallocated_amount"] == "20.00"
    services.cash_append_allocations(
        finance,
        original["id"],
        dict(
            version=1,
            idempotency_key="now-allocate",
            allocations=[dict(receivable_id=debts[0].pk, amount="20")],
        ),
    )
    assert SettlementReceipt.objects.get(cash_entry_id=original["id"]).amount == 100


def test_actual_return_cannot_be_replaced_with_unlinked_fact(finance):
    original = services.cash_create_entry(finance, miscellaneous())
    returned = services.cash_refund_entry(
        finance,
        original["id"],
        dict(
            version=1,
            bank_account_id=default_cash_account().pk,
            kind="REFUND",
            business_date="2026-01-03",
            amount="20",
            summary="returned",
            reason="actual",
            evidence_reference="bank",
            idempotency_key="lineage-return",
        ),
    )
    replacement = {
        **miscellaneous(),
        "purpose": "OTHER_INCOME",
        "income": "20",
        "expense": "0",
        "idempotency_key": "lineage-lost",
    }
    with pytest.raises(HttpError, match="原流水"):
        services.cash_correct_entry(
            finance,
            returned["id"],
            dict(
                version=1,
                reason="wrong date",
                evidence_reference="bank",
                idempotency_key="lineage-correct",
                replacement=replacement,
            ),
        )
    assert CashJournalEntry.objects.get(pk=returned["id"]).status == "ACTIVE"
    assert services.cash_entry(finance, original["id"])["refundable_amount"] == "30.00"
    assert CashJournalEntry.objects.count() == 2


def test_attributed_approval_return_preserves_gross_link_capacity(config, finance):
    first = record(config, "CORPORATE_PAYMENT")
    second = record(config, "EXPENSE_CLAIM")
    original = services.cash_create_entry(
        finance,
        dict(
            bank_account_id=default_cash_account().pk,
            business_date="2026-01-02",
            payer="supplier",
            summary="actual",
            expense="100",
            idempotency_key="gross",
            allocations=[dict(finance_approval_id=first.pk, amount="50")],
        ),
    )
    line = CashJournalAllocation.objects.get(entry_id=original["id"])
    services.cash_refund_entry(
        finance,
        original["id"],
        dict(
            version=1,
            bank_account_id=default_cash_account().pk,
            kind="REFUND",
            business_date="2026-01-03",
            amount="20",
            summary="returned",
            reason="actual",
            evidence_reference="bank",
            idempotency_key="gross-return",
            return_allocations=[dict(original_allocation_id=str(line.pk), amount="20")],
        ),
    )
    assert services.cash_entry(finance, original["id"])["unallocated_amount"] == "50.00"
    assert (
        next(row for row in services.cash_entries(finance)["items"] if row["id"] == original["id"])[
            "unallocated_amount"
        ]
        == "50.00"
    )
    services.cash_append_allocations(
        finance,
        original["id"],
        dict(
            version=1,
            idempotency_key="gross-append",
            allocations=[dict(finance_approval_id=second.pk, amount="50")],
        ),
    )
    assert integration_services.finance_payment_target(finance, first.pk)["paid_amount"] == "50.00"
    assert integration_services.finance_payment_target(finance, second.pk)["paid_amount"] == "50.00"


@pytest.mark.django_db(transaction=True)
def test_residual_refund_and_append_are_serialized(finance, debts):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connections

    from modules.iam.models import User

    original = services.cash_create_entry(
        finance,
        payload(debts[0], income="100", allocations=[dict(receivable_id=debts[0].pk, amount="80")]),
    )
    barrier = Barrier(2)

    def write(index):
        close_old_connections()
        try:
            actor = User.objects.get(pk=finance.pk)
            barrier.wait(timeout=10)
            try:
                if index:
                    services.cash_append_allocations(
                        actor,
                        original["id"],
                        dict(
                            version=1,
                            idempotency_key="race-append",
                            allocations=[dict(receivable_id=debts[0].pk, amount="20")],
                        ),
                    )
                else:
                    services.cash_refund_entry(
                        actor,
                        original["id"],
                        dict(
                            version=1,
                            bank_account_id=default_cash_account().pk,
                            kind="REFUND",
                            business_date=original["business_date"],
                            amount="20",
                            summary="return",
                            reason="actual",
                            evidence_reference="bank",
                            idempotency_key="race-refund",
                        ),
                    )
                return 200
            except HttpError as exc:
                return exc.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, range(2)))
    assert results.count(200) == 1
    assert next(status for status in results if status != 200) in {409, 422}
    receipt = SettlementReceipt.objects.get(cash_entry_id=original["id"])
    returned = sum(
        row.expense for row in CashJournalEntry.objects.filter(original_entry_id=original["id"])
    )
    assert receipt.amount + returned == 100


@pytest.mark.parametrize(
    "approval_kind,return_kind", [("EXPENSE_CLAIM", "REFUND"), ("LOAN_REQUEST", "LOAN_REPAYMENT")]
)
def test_split_return_replacement_rejected_on_retries(config, finance, approval_kind, return_kind):
    source = record(config, approval_kind)
    original = services.cash_create_entry(
        finance,
        dict(
            bank_account_id=default_cash_account().pk,
            business_date="2026-01-02",
            payer="recipient",
            summary="actual",
            expense="100",
            idempotency_key="split-origin",
            allocations=[dict(finance_approval_id=source.pk, amount="100")],
        ),
    )
    source_line = CashJournalAllocation.objects.get(entry_id=original["id"])
    returned = services.cash_refund_entry(
        finance,
        original["id"],
        dict(
            version=1,
            bank_account_id=default_cash_account().pk,
            kind=return_kind,
            business_date="2026-01-03",
            amount="20",
            summary="returned",
            reason="actual",
            evidence_reference="bank",
            idempotency_key="split-return",
            return_allocations=[dict(original_allocation_id=str(source_line.pk), amount="20")],
        ),
    )
    correction = dict(
        version=1,
        reason="wrong date",
        evidence_reference="bank",
        idempotency_key="split-correction",
        replacement={**miscellaneous(), "idempotency_key": "split-replacement"},
    )
    for _ in range(2):
        with pytest.raises(HttpError, match="原流水"):
            services.cash_correct_entry(finance, returned["id"], correction)
    saved = CashJournalEntry.objects.get(pk=returned["id"])
    assert saved.status == "ACTIVE" and saved.original_entry_id == original["id"]
    assert CashJournalAllocation.objects.get(entry=saved).return_of_id == source_line.pk
    assert CashJournalEntry.objects.count() == 2
    # Repayment reduces the loan balance without reopening its disbursement quota.
    target = integration_services.finance_payment_target(finance, source.pk)
    assert target["unpaid_amount"] == ("0.00" if approval_kind == "LOAN_REQUEST" else "20.00")
    assert returned["can_correct"]
    del correction["replacement"]
    assert services.cash_correct_entry(finance, returned["id"], correction)["status"] == "VOIDED"
    assert (
        integration_services.finance_payment_target(finance, source.pk)["payment_status"] == "PAID"
    )


def test_loan_offset_reserves_return_capacity_and_blocks_correction(finance, monkeypatch):
    from decimal import Decimal

    from modules.annotation.use_cases.operations.cash_adjustments import remaining_return

    row = services.cash_create_entry(finance, miscellaneous())
    entry = CashJournalEntry.objects.get(pk=row["id"])
    monkeypatch.setattr(services, "loan_allocation_offset_totals", lambda ids: {1: Decimal("40")})
    assert remaining_return(entry) == Decimal("10")
    with pytest.raises(HttpError, match="抵扣"):
        services.cash_correct_entry(
            finance,
            entry.pk,
            dict(
                version=entry.version,
                reason="fix",
                evidence_reference="bank",
                idempotency_key="offset-correction",
            ),
        )
    entry.refresh_from_db()
    assert entry.status == "ACTIVE"
