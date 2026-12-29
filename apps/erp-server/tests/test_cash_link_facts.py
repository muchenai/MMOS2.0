"""Cash links read like documents without extending source access or rewriting history."""

import json
from copy import deepcopy

import pytest
from django.contrib.auth.models import Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)
from tests.test_finance_1030_cash import debts as debts
from tests.test_finance_1030_cash import finance as finance
from tests.test_finance_1030_cash import payload
from tests.test_finance_approval_records import APP
from tests.test_finance_approval_records import config as config
from tests.test_finance_approval_records import configure as configure
from tests.test_finance_payment_targets import cash, record

from finance_test_helpers import business_values, grant_finance
from modules.annotation import services
from modules.annotation.models.acceptance import AcceptanceEvent
from modules.annotation.models.acceptance_groups import (
    AcceptanceApprovalGroup,
    AcceptanceApprovalMember,
)
from modules.annotation.models.cash_journal import (
    CashJournalAllocation,
    CashJournalEntry,
    CashJournalRevision,
)
from modules.iam.models import User
from modules.integration.models import FeishuSyncConfig, FeishuTenant

pytestmark = pytest.mark.django_db


def cash_viewer(*, approval=False):
    actor = User.objects.create_user(username="cash-link-reader")
    permissions = [("annotation", "view_cash_journal")]
    if approval:
        permissions.append(("integration", "view_finance_approval"))
    for app, code in permissions:
        actor.user_permissions.add(
            Permission.objects.get(content_type__app_label=app, codename=code)
        )
    return actor


def invoice_reader(settings, *, project_scope="all"):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="cash-link-reader")
    grant_finance(person, "cash", "invoice", "receivable")
    grant_operation(person, "annotation.view_cash_journal")
    grant_operation(person, "annotation.view_project", project_scope)
    invoice_scope = grant_operation(person, "annotation.view_settlement_invoice")
    grant_operation(person, "annotation.view_settlement_receivable")
    return actor, person, invoice_scope


def test_invoice_read_only_actor_gets_labels_and_history_does_not_change(finance, debts, settings):
    debt = debts[0]
    debt.batch.acceptance_no = "CL00000001"
    debt.batch.save(update_fields=["acceptance_no"])
    created = services.cash_create_entry(finance, payload(debt))
    revision = CashJournalRevision.objects.get(entry_id=created["id"], version=1)
    original = deepcopy(revision.snapshot)
    actor, _, _ = invoice_reader(settings)
    output = services.cash_entry(actor, created["id"])
    business = output["allocations"][0]["business"]
    assert business["field_access"]["business_label"]["read"] == "full"
    assert business_values(business) == {
        "kind": "INVOICE",
        "label": debt.invoice_allocation.invoice.invoice_no,
        "detail_path": f"/invoices/{debt.invoice_allocation.invoice_id}",
        "project_name": debt.project.project_name,
        "project_code": debt.project.project_code,
        "acceptance_no": "CL00000001",
        "approval_type": "",
    }
    assert output["history"][0]["snapshot"]["allocations"][0]["business"] == business
    assert not services.operating_capabilities(actor)["can_manage_cash"]
    revision.refresh_from_db()
    assert revision.snapshot == original
    assert "business" not in revision.snapshot["allocations"][0]


def test_revocation_hides_both_current_and_history_source_metadata(finance, debts, settings):
    created = services.cash_create_entry(finance, payload(debts[0]))
    actor, _, permission = invoice_reader(settings)
    assert services.cash_entry(actor, created["id"])["allocations"][0]["business"]
    permission.delete()
    output = services.cash_entry(actor, created["id"])
    assert output["allocations"][0]["business"] is None
    assert output["history"][0]["snapshot"]["allocations"][0]["business"] is None
    assert debts[0].invoice_allocation.invoice.invoice_no not in json.dumps(output, default=str)


def test_partial_merged_invoice_scope_never_discloses_a_visible_members_source(
    finance, debts, settings
):
    first, second = debts
    created = services.cash_create_entry(finance, payload(first))
    group = AcceptanceApprovalGroup.objects.create(
        customer=first.project.customer,
        total_amount="10000.00",
        approved_by=finance,
        approved_at=timezone.now(),
        idempotency_key="merged-link-fixture",
        request_hash="f" * 64,
    )
    for debt in debts:
        event = AcceptanceEvent.objects.create(
            batch=debt.batch, action="APPROVE", after={}, recorded_by=finance
        )
        AcceptanceApprovalMember.objects.create(
            group=group,
            batch=debt.batch,
            amount=debt.amount,
            snapshot={},
            source_event=event,
        )
    invoice = first.invoice_allocation.invoice
    invoice.project = None
    invoice.group = group
    invoice.save(update_fields=["project", "group"])
    actor, person, invoice_scope = invoice_reader(settings)
    # Since FIN-019 the merged invoice's whole-member check uses the invoice ledger scope,
    # not 查看项目.
    invoice_scope.scope = "self"
    invoice_scope.save(update_fields=["scope"])
    first.project.pm = person
    first.project.save(update_fields=["pm"])
    assert second.project.pm_id != person.pk
    output = services.cash_entry(actor, created["id"])
    assert output["allocations"][0]["business"] is None
    invoice_scope.scope = "all"
    invoice_scope.save(update_fields=["scope"])
    assert services.cash_entry(actor, created["id"])["allocations"][0]["business"]


def test_cash_permission_alone_does_not_disclose_invoice_identity(finance, debts):
    created = services.cash_create_entry(finance, payload(debts[0]))
    actor = cash_viewer()
    output = services.cash_entry(actor, created["id"])
    assert output["allocations"][0]["business"] is None
    assert output["history"][0]["snapshot"]["allocations"][0]["business"] is None


def test_each_history_version_keeps_its_original_associations(finance, debts):
    created = services.cash_create_entry(finance, payload(debts[0]))
    result = services.cash_append_allocations(
        finance,
        created["id"],
        {
            "version": created["version"],
            "idempotency_key": "append-another-history-source",
            "allocations": [{"receivable_id": debts[1].pk, "amount": "1000.00"}],
        },
    )
    histories = result["history"]
    assert len(histories[0]["snapshot"]["allocations"]) == 1
    assert len(histories[1]["snapshot"]["allocations"]) == 2
    assert {line["business"]["label"] for line in histories[0]["snapshot"]["allocations"]} == {
        "CASH-INV-1"
    }
    assert {line["business"]["label"] for line in histories[1]["snapshot"]["allocations"]} == {
        "CASH-INV-1",
        "CASH-INV-2",
    }
    for snapshot in CashJournalRevision.objects.filter(entry_id=created["id"]).values_list(
        "snapshot", flat=True
    ):
        assert all("business" not in line for line in snapshot["allocations"])


def test_legacy_free_text_is_not_resolved_even_when_it_looks_like_a_real_id(finance, debts):
    entry = CashJournalEntry.objects.create(
        business_date=timezone.localdate(),
        payer="历史付款人",
        summary="历史现金",
        income="10.00",
        created_by=finance,
        idempotency_key="legacy-link",
        request_hash="fixture",
    )
    line = CashJournalAllocation.objects.create(
        entry=entry, category="INVOICE", object_key=f"receivable/{debts[0].pk}", amount="10.00"
    )
    output = services.cash_entry(finance, entry.pk)
    assert output["allocations"][0]["business"] is None
    line.refresh_from_db()
    assert line.receivable_id is None


@pytest.mark.parametrize("identity", ["1", True, -1, 0])
def test_old_history_does_not_trust_untyped_ids_or_embedded_business(finance, debts, identity):
    created = services.cash_create_entry(finance, payload(debts[0]))
    revision = CashJournalRevision.objects.get(entry_id=created["id"], version=1)
    snapshot = deepcopy(revision.snapshot)
    snapshot["allocations"][0].update(
        receivable_id=identity,
        business={"label": "untrusted", "detail_path": "https://evil.invalid"},
    )
    revision.snapshot = snapshot
    revision.save(update_fields=["snapshot"])
    output = services.cash_entry(finance, created["id"])
    assert output["history"][0]["snapshot"]["allocations"][0]["business"] is None
    revision.refresh_from_db()
    assert revision.snapshot == snapshot


def test_approval_labels_use_read_scope_even_when_reread_and_payment_are_unavailable(config):
    actor = cash_viewer(approval=True)
    approval = record(
        config,
        project_name="报销项目",
        project_code="CLAIM-ONE",
        currency="USD",
        read_status="FAILED",
        read_at=None,
        last_success_at=None,
    )
    entry = cash(actor, approval)
    config.read_enabled = False
    config.save(update_fields=["read_enabled"])
    output = services.cash_entry(actor, entry.pk)
    assert business_values(output["allocations"][0]["business"]) == {
        "kind": "FINANCE_APPROVAL",
        "label": approval.source_instance_code,
        "detail_path": f"/finance/approvals/records/{approval.pk}",
        "project_name": "报销项目",
        "project_code": "CLAIM-ONE",
        "acceptance_no": "",
        "approval_type": "EXPENSE_CLAIM",
    }
    approval.refresh_from_db()
    assert approval.currency == "USD" and approval.read_status == "FAILED"


@pytest.mark.parametrize("hidden", ["permission", "tenant", "application"])
def test_cash_read_never_bypasses_approval_source_visibility(config, hidden):
    actor = cash_viewer(approval=hidden != "permission")
    approval = record(config)
    if hidden == "tenant":
        other = FeishuTenant.objects.create(tenant_key="other-tenant")
        config = FeishuSyncConfig.objects.create(app_id=APP, tenant=other, company=config.company)
        approval.config = config
        approval.tenant_key = other.tenant_key
        approval.save(update_fields=["config", "tenant_key"])
    elif hidden == "application":
        approval.app_id = APP + "-other"
        approval.save(update_fields=["app_id"])
    entry = cash(actor, approval)
    output = services.cash_entry(actor, entry.pk)
    assert output["allocations"][0]["business"] is None
    assert approval.source_instance_code not in json.dumps(output, default=str)


def test_missing_history_target_is_hidden_without_erasing_the_snapshot(finance, debts):
    created = services.cash_create_entry(finance, payload(debts[0]))
    revision = CashJournalRevision.objects.get(entry_id=created["id"], version=1)
    snapshot = deepcopy(revision.snapshot)
    snapshot["allocations"][0]["receivable_id"] = 99999999
    revision.snapshot = snapshot
    revision.save(update_fields=["snapshot"])
    output = services.cash_entry(finance, created["id"])
    assert output["history"][0]["snapshot"]["allocations"][0]["business"] is None
    revision.refresh_from_db()
    assert revision.snapshot == snapshot


def test_batch_query_count_is_stable_across_page_rows_and_history_versions(finance, debts):
    created = services.cash_create_entry(finance, payload(debts[0]))
    with CaptureQueriesContext(connection) as first_page:
        services.cash_entries(finance)
    with CaptureQueriesContext(connection) as first_detail:
        services.cash_entry(finance, created["id"])
    original = CashJournalRevision.objects.get(entry_id=created["id"], version=1).snapshot
    for index in range(2, 22):
        CashJournalRevision.objects.create(
            entry_id=created["id"],
            version=index,
            actor=finance,
            action="allocated",
            snapshot=original,
        )
        entry = CashJournalEntry.objects.create(
            business_date=timezone.localdate(),
            payer="批量付款人",
            summary="批量查询",
            income="10.00",
            created_by=finance,
            idempotency_key=f"batch-link-{index}",
            request_hash="fixture",
        )
        CashJournalAllocation.objects.create(
            entry=entry, receivable=debts[0], category="INVOICE", amount="10.00"
        )
    with CaptureQueriesContext(connection) as many_page:
        output = services.cash_entries(finance)
    with CaptureQueriesContext(connection) as many_detail:
        detail = services.cash_entry(finance, created["id"])
    assert output["total"] == 21 and len(detail["history"]) == 21
    assert len(many_page) == len(first_page)
    assert len(many_detail) == len(first_detail)
    assert all(item["allocations"][0]["business"] for item in output["items"])
