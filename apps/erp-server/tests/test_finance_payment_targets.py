"""Source-authorized payment targets and live cash projections."""

from decimal import Decimal

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError
from tests.test_finance_1030_cash import debts as debts
from tests.test_finance_1030_cash import default_cash_account
from tests.test_finance_1030_cash import finance as finance
from tests.test_finance_approval_records import (
    APP,
    DEFINITIONS,
    TENANT,
    granular_actor,
)
from tests.test_finance_approval_records import (
    actor as actor,
)
from tests.test_finance_approval_records import (
    config as config,
)
from tests.test_finance_approval_records import (
    configure as configure,
)

from finance_test_helpers import grant_finance
from modules.annotation.models.cash_journal import CashJournalAllocation, CashJournalEntry
from modules.integration import services
from modules.integration.models import FinanceApprovalRecord
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db


def record(config, kind="EXPENSE_CLAIM", **changes):
    values = {
        "config": config,
        "app_id": APP,
        "tenant_key": TENANT,
        "approval_type": kind,
        "source_approval_code": DEFINITIONS[kind],
        "source_instance_code": f"target-{kind}",
        "conclusion": "APPROVED",
        "approved_amount": Decimal("100.00"),
        "currency": "CNY",
        "read_at": timezone.now(),
        "last_success_at": timezone.now(),
        "read_status": "READ",
    }
    values.update(changes)
    return FinanceApprovalRecord.objects.create(**values)


def cash(actor, row, *, amount="30.00", status="ACTIVE", opening=False):
    entry = CashJournalEntry.objects.create(
        inclusion_state="POSTED",
        business_date="2026-10-25",
        payer="合成付款对象",
        summary="合成付款记录",
        expense="50.00",
        income="0.00",
        is_opening=opening,
        status=status,
        created_by=actor,
        idempotency_key=f"entry-{CashJournalEntry.objects.count()}",
        request_hash="f" * 64,
    )
    CashJournalAllocation.objects.create(
        entry=entry,
        finance_approval=row,
        category="审批",
        object_key=str(row.pk),
        amount=amount,
    )
    return entry


def test_candidates_include_controlled_cny_successful_sources(config, actor, debts):
    expense = record(config)
    record(config, "CORPORATE_PAYMENT", currency="USD")
    project = record(config, "PROJECT_PAYMENT", project=debts[0].project, project_match="MATCHED")
    record(config, "LOAN_REQUEST", last_success_at=None)
    page = services.list_finance_payment_targets(actor)
    assert [item["id"] for item in page["items"]] == [project.pk, expense.pk]
    assert page["total"] == 2 and page["items"][0]["paid_amount"] == "0.00"


@pytest.mark.parametrize(
    "kind,changes,message",
    [
        ("PROJECT_PAYMENT", {"conclusion": "PENDING"}, "通过结论"),
        ("CORPORATE_PAYMENT", {"currency": "USD"}, "外币"),
        ("EXPENSE_CLAIM", {"last_success_at": None}, "成功读取"),
        ("LOAN_REQUEST", {"source_approval_code": "untrusted"}, "来源配置"),
    ],
)
def test_direct_payment_target_revalidates_source_and_currency(
    config, actor, kind, changes, message
):
    row = record(config, kind, **changes)
    with pytest.raises(HttpError, match=message):
        services.finance_payment_target(actor, row.pk)


def test_payment_projection_comes_only_from_effective_cash_allocations(config, actor):
    row = record(config)
    cash(actor, row)
    cash(actor, row, status="VOIDED")
    cash(actor, row, opening=True)
    target = services.finance_payment_target(actor, row.pk)
    assert target["paid_amount"] == "30.00" and target["unpaid_amount"] == "70.00"
    assert target["payment_status"] == "PARTIAL"
    detail = services.finance_approval_detail(actor, row.pk)
    page = services.finance_approval_records(actor)
    assert detail["paid_amount"] == page["items"][0]["paid_amount"] == "30.00"
    row.refresh_from_db()
    assert row.approved_amount == Decimal("100.00") and row.conclusion == "APPROVED"


def test_real_expense_command_and_append_update_each_approval_only_once(config, actor):
    from modules.annotation import services as annotation_services

    for code in ("view_cash_journal", "manage_cash_journal"):
        actor.user_permissions.add(
            Permission.objects.get(content_type__app_label="annotation", codename=code)
        )
    first = record(config)
    second = record(config, "LOAN_REQUEST", approved_amount="200.00")
    payload = {
        "bank_account_id": default_cash_account().pk,
        "business_date": "2026-10-25",
        "payer": "合成付款对象",
        "summary": "合成多审批实际付款",
        "expense": "250.00",
        "idempotency_key": "actual-payment-command",
        "allocations": [
            {"finance_approval_id": first.pk, "amount": "80.00"},
            {"finance_approval_id": second.pk, "amount": "100.00"},
        ],
    }
    with pytest.raises(PermissionDenied):
        annotation_services.cash_create_entry(actor, payload)
    actor.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="iam",
            codename__in=[
                "fin_bank_bank_id_view",
                "fin_bank_name_view",
                "fin_cash_bank_account_id_edit",
                "fin_cash_bank_account_id_view",
            ],
        )
    )
    created = annotation_services.cash_create_entry(actor, payload)
    assert created["unallocated_amount"] == "70.00"
    assert annotation_services.cash_create_entry(actor, payload)["id"] == created["id"]
    assert CashJournalEntry.objects.count() == 1
    assert services.finance_approval_detail(actor, first.pk)["paid_amount"] == "80.00"
    assert services.finance_approval_detail(actor, second.pk)["paid_amount"] == "100.00"
    appended = {
        "version": created["version"],
        "idempotency_key": "append-payment-command",
        "allocations": [{"finance_approval_id": second.pk, "amount": "50.00"}],
    }
    result = annotation_services.cash_append_allocations(actor, created["id"], appended)
    assert result["expense"] == "250.00" and result["unallocated_amount"] == "20.00"
    annotation_services.cash_append_allocations(actor, created["id"], appended)
    assert services.finance_approval_detail(actor, second.pk)["paid_amount"] == "150.00"
    assert services.finance_approval_detail(actor, first.pk)["unpaid_amount"] == "20.00"
    first.refresh_from_db()
    second.refresh_from_db()
    assert first.approved_amount == Decimal("100.00")
    assert second.approved_amount == Decimal("200.00")
    assert first.conclusion == second.conclusion == "APPROVED"
    assert CashJournalEntry.objects.count() == 1


def test_source_update_preserves_paid_amount_and_surfaces_difference(config, actor):
    row = record(config)
    cash(actor, row, amount="80.00")
    row.approved_amount = Decimal("50.00")
    row.read_status = "FAILED"
    row.failure_reason = "retained_source_test"
    row.save()
    detail = services.finance_approval_detail(actor, row.pk)
    assert detail["paid_amount"] == "80.00" and detail["unpaid_amount"] == "0.00"
    assert detail["payment_difference"] == "30.00"
    assert detail["payment_status"] == "OVERPAID" and detail["failure_reason"]
    assert services.finance_payment_target(actor, row.pk)["paid_amount"] == "80.00"


def test_unknown_approved_amount_and_foreign_currency_are_not_claimed_paid_or_zero(config, actor):
    row = record(config, approved_amount=None)
    detail = services.finance_approval_detail(actor, row.pk)
    assert detail["paid_amount"] == "0.00" and detail["unpaid_amount"] is None
    assert detail["payment_status"] == "UNKNOWN"
    row.currency = "USD"
    row.save()
    detail = services.finance_approval_detail(actor, row.pk)
    assert detail["paid_amount"] is detail["unpaid_amount"] is detail["payment_status"] is None


def test_revoked_permission_cannot_query_targets_or_paid_projection(config, actor):
    row = record(config)
    actor.user_permissions.clear()
    with pytest.raises(PermissionDenied):
        services.list_finance_payment_targets(actor)
    with pytest.raises(PermissionDenied):
        services.finance_payment_target(actor, row.pk)


def test_disabled_source_can_be_read_but_is_not_a_new_payment_target(config, actor):
    row = record(config)
    config.read_enabled = False
    config.save()
    assert services.finance_approval_detail(actor, row.pk)["approved_amount"] == "100.00"
    assert not services.list_finance_payment_targets(actor)["items"]
    with pytest.raises(HttpError, match="来源配置"):
        services.finance_payment_target(actor, row.pk)


def test_granular_company_isolation_prevents_cross_company_payment_target(config, settings):
    from tests.granular_helpers import grant_operation

    from modules.hr.models import EmploymentAssignment, Person
    from modules.organization.models import Position

    actor, person = granular_actor(settings)
    grant_finance(person, "finance_approval")
    grant_operation(person, "integration.view_finance_approval", "all")
    local = record(config)
    other_company = Organization.objects.create(
        organization_code="OTHER-FINANCE",
        organization_name="其他公司",
        organization_type="COMPANY",
    )
    assert [item["id"] for item in services.list_finance_payment_targets(actor)["items"]] == [
        local.pk
    ]
    # One financial app/tenant has exactly one bound company. Move the synthetic
    # employee's complete assignment fixture to another company to exercise the
    # same cross-company access boundary without creating an impossible config.
    Organization.objects.filter(pk=person.organization_id).update(
        company=other_company, parent=other_company
    )
    Position.objects.filter(pk=person.position_id).update(company=other_company)
    Person.objects.filter(pk=person.pk).update(company=other_company)
    EmploymentAssignment.objects.filter(person=person).update(company=other_company)
    assert not services.list_finance_payment_targets(actor)["items"]
    with pytest.raises(Http404):
        services.finance_payment_target(actor, local.pk)


def test_offset_source_requires_trusted_applicant(config, actor):
    row = record(config)
    with pytest.raises(HttpError, match="身份"):
        services.finance_offset_source(actor, row.pk, write=True)
    row.source_applicant_open_id = "ou_verified"
    row.save()
    result = services.finance_offset_source(actor, row.pk)
    assert result["employee_key"] == f"{TENANT}:{APP}:ou_verified"
    assert result["company_key"] == str(config.company_id)


def test_expense_remaining_accounts_for_offset_without_fake_paid(config, actor, monkeypatch):
    from modules.annotation import services as annotation

    row = record(config)
    cash(actor, row)
    monkeypatch.setattr(
        annotation, "expense_loan_offset_totals", lambda ids: {row.pk: Decimal("50")}, raising=False
    )
    result = services.finance_payment_target(actor, row.pk)
    assert result["paid_amount"] == "30.00"
    assert result["unpaid_amount"] == "20.00"


def test_unknown_expense_amount_rejected_before_cash_cap(config, actor):
    row = record(config, approved_amount=None, conclusion="PENDING")
    with pytest.raises(HttpError, match="批准金额"):
        services.finance_payment_target_for_cash_write(actor, row.pk)


def test_fully_offset_expense_is_settled_without_fake_cash(config, actor, monkeypatch):
    from modules.annotation import services as annotation

    row = record(config)
    monkeypatch.setattr(
        annotation, "expense_loan_offset_totals", lambda ids: {row.pk: Decimal("100")}
    )
    detail = services.finance_approval_detail(actor, row.pk)
    assert detail["payment_status"] == "PAID"
    assert detail["paid_amount"] == "0.00"
    assert detail["unpaid_amount"] == "0.00"
    assert detail["payment_difference"] == "0.00"


def test_list_candidates_excludes_unapproved_or_zero_amount_records(config, actor):
    valid = record(config, "CORPORATE_PAYMENT", source_instance_code="ok-corp")
    record(config, "CORPORATE_PAYMENT", source_instance_code="rej-corp", conclusion="REJECTED")
    record(config, "LOAN_REQUEST", source_instance_code="pending-loan", conclusion="PENDING")
    record(
        config, "LOAN_REQUEST", source_instance_code="zero-loan", approved_amount=Decimal("0.00")
    )
    record(config, "EXPENSE_CLAIM", source_instance_code="null-exp", approved_amount=None)
    page = services.list_finance_payment_targets(actor)
    assert [item["id"] for item in page["items"]] == [valid.pk]
