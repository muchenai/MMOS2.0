"""Task 2 review regressions: aliases, ordering and batch IAM query growth."""

from copy import deepcopy
from decimal import Decimal

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from finance_test_helpers import grant_finance
from granular_helpers import grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services
from modules.annotation.models import AcceptanceBatch, AcceptanceBillingRequest
from modules.annotation.models.acceptance import AcceptanceEvent
from modules.annotation.models.acceptance_groups import (
    AcceptanceApprovalGroup,
    AcceptanceApprovalMember,
    AcceptanceGroupHandoff,
    AcceptanceGroupHandoffAttempt,
)
from modules.annotation.models.cash_journal import (
    CashJournalAllocation,
    CashJournalEntry,
    CashJournalRevision,
)
from modules.annotation.use_cases.operations.cash_queries import entry_snapshot
from test_finance_approval_records import config as config
from test_finance_payment_targets import record
from test_granular_settlement import facts, grant
from test_rev7_group_invoices import approved_group
from test_rev7_group_invoices import configure as configure

pytestmark = pytest.mark.django_db


def seeded_cash(ctx, *, receivable=None, approval=None, key="entry", day="2026-10-20"):
    entry = CashJournalEntry.objects.create(
        business_date=day,
        payer="Synthetic",
        summary="Synthetic",
        income="10.00" if not approval else "0.00",
        expense="10.00" if approval else "0.00",
        created_by=ctx.actor,
        idempotency_key=key,
        request_hash="test",
    )
    if receivable or approval:
        CashJournalAllocation.objects.create(
            entry=entry,
            receivable=receivable,
            finance_approval=approval,
            category="EXPENSE_CLAIM" if approval else "INVOICE",
            object_key=f"finance-approval/{approval.pk}"
            if approval
            else f"receivable/{receivable.pk}",
            amount="10.00",
        )
        entry.refresh_from_db()
        CashJournalRevision.objects.create(
            entry=entry,
            version=1,
            actor=ctx.actor,
            action="created",
            snapshot=entry_snapshot(entry),
        )
    return entry


@pytest.mark.parametrize("target", ["receivable", "finance_approval"])
@pytest.mark.parametrize("history_without_typed_id", [False, True])
def test_cash_association_denial_hides_current_and_history_object_alias(
    settings, config, target, history_without_typed_id
):
    ctx = create_settlement_context(settings)
    grant(ctx, "view_cash_journal")
    grant_finance(ctx.person, "cash")
    target_row = facts(ctx)[1] if target == "receivable" else record(config)
    entry = seeded_cash(
        ctx,
        receivable=target_row if target == "receivable" else None,
        approval=target_row if target == "finance_approval" else None,
    )
    revision = CashJournalRevision.objects.get(entry=entry)
    if history_without_typed_id:
        revision.snapshot["allocations"][0].pop(target + "_id")
        revision.save(update_fields=["snapshot"])
    before = deepcopy(revision.snapshot)
    assert services.cash_entry(ctx.actor, entry.pk)["allocations"][0]["object_key"]
    grant_operation(ctx.person, f"iam.fin_cash_{target}_id_view", effect="deny")
    result = services.cash_entry(ctx.actor, entry.pk)
    for line in (result["allocations"][0], result["history"][0]["snapshot"]["allocations"][0]):
        assert line.get(target + "_id") is None
        assert line["object_key"] is None
        assert line["field_access"]["object_key"]["read"] == "hidden"
    revision.refresh_from_db()
    assert revision.snapshot == before


def test_cash_category_cannot_copy_denied_approval_type(settings, config):
    ctx = create_settlement_context(settings)
    grant(ctx, "view_cash_journal")
    grant_finance(ctx.person, "cash")
    entry = seeded_cash(ctx, approval=record(config))
    grant_operation(ctx.person, "iam.fin_cash_approval_type_view", effect="deny")
    result = services.cash_entry(ctx.actor, entry.pk)
    for line in (result["allocations"][0], result["history"][0]["snapshot"]["allocations"][0]):
        assert line["category"] is None
        assert line["field_access"]["category"]["read"] == "hidden"


@pytest.mark.parametrize("query", [{}, {"effective_only": True}])
def test_hidden_business_date_uses_technical_id_order_before_pagination(settings, query):
    ctx = create_settlement_context(settings)
    grant(ctx, "view_cash_journal")
    grant_finance(ctx.person, "cash")
    rows = [
        seeded_cash(ctx, key=f"sort-{i}", day=day)
        for i, day in enumerate(("2026-10-30", "2026-10-10", "2026-10-20"))
    ]
    # Effective cash counts only posted entries; new entries default to pending review.
    CashJournalEntry.objects.filter(pk__in=[row.pk for row in rows]).update(
        inclusion_state="POSTED"
    )
    assert [row["id"] for row in services.cash_entries(ctx.actor, **query)["items"]] == [
        rows[i].pk for i in (0, 2, 1)
    ]
    grant_operation(ctx.person, "iam.fin_cash_business_date_view", effect="deny")
    page = services.cash_entries(ctx.actor, **query)
    assert [row["id"] for row in page["items"]] == [row.pk for row in reversed(rows)]
    assert all(row["business_date"] is None for row in page["items"])
    assert (
        services.cash_entries(ctx.actor, offset=1, limit=1, **query)["items"][0]["id"] == rows[1].pk
    )


def add_zero_member(group, project, actor, sequence):
    batch = AcceptanceBatch.objects.create(
        project=project,
        sequence=sequence,
        title=f"Zero {sequence}",
        amount="0.00",
        workflow_version=2,
        status="ACCEPTED",
        recorded_by=actor,
    )
    event = AcceptanceEvent.objects.create(batch=batch, action="APPROVE", recorded_by=actor)
    request = AcceptanceBillingRequest.objects.create(
        batch=batch,
        project=project,
        customer=project.customer,
        pm=project.pm,
        project_name=project.project_name,
        project_code=project.project_code,
        customer_name=project.customer.customer_name,
        customer_full_name=project.customer.customer_full_name,
        taxpayer_id=project.customer.taxpayer_id,
        pm_name=project.pm.name,
        acceptance_no=f"Z{batch.pk:09d}",
        amount="0.00",
        approved_at=timezone.now(),
        source_event=event,
        created_by=actor,
    )
    AcceptanceApprovalMember.objects.create(
        group=group,
        batch=batch,
        amount="0.00",
        source_event=event,
        snapshot={
            "project_id": project.pk,
            "project_name": project.project_name,
            "project_code": project.project_code,
            "customer_name": project.customer.customer_name,
            "acceptance_no": request.acceptance_no,
        },
    )
    return request


def iam_lookups(captured):
    return [
        row["sql"]
        for row in captured
        if row["sql"].lstrip().upper().startswith("SELECT")
        and any(
            marker in row["sql"] for marker in ('"iam_', '"auth_permission', '"django_content_type')
        )
    ]


def capture_rolled_back(command):
    with transaction.atomic():
        with CaptureQueriesContext(connection) as captured:
            result = command()
        queries = iam_lookups(captured.captured_queries)
        transaction.set_rollback(True)
    return result, queries


def test_retired_group_zero_write_leaves_read_projection_bounded_per_member(settings):
    ctx = create_settlement_context(settings)
    grant(ctx, "view_settlement_invoice", "create_settlement_invoice")
    grant_finance(ctx.person, "invoice")
    group = AcceptanceApprovalGroup.objects.create(
        customer=ctx.project.customer,
        total_amount="0.00",
        approved_by=ctx.actor,
        approved_at=timezone.now(),
        idempotency_key="zero-growth",
        request_hash="test",
    )
    AcceptanceGroupHandoff.objects.create(group=group, status="READY")
    add_zero_member(group, ctx.project, ctx.actor, 2)

    def command():
        from ninja.errors import HttpError

        with pytest.raises(HttpError) as retired:
            services.complete_zero_acceptance_group(
                ctx.actor, group.pk, {"reason": "No invoice needed"}
            )
        assert retired.value.status_code == 409
        return services.acceptance_group_detail(ctx.actor, group.pk, finance=True)

    one, one_queries = capture_rolled_back(command)
    assert one["finance_status"] != "COMPLETED"
    for sequence in (3, 4, 5):
        add_zero_member(group, ctx.project, ctx.actor, sequence)
    many, many_queries = capture_rolled_back(command)
    assert many["finance_status"] != "COMPLETED"
    assert len(many["members"]) == 4
    print(f"IAM lookups: {len(one_queries)} -> {len(many_queries)}")
    assert len(many_queries) <= len(one_queries), (len(one_queries), len(many_queries))


@pytest.mark.parametrize("denied", [False, True])
def test_handoff_history_owns_metadata_without_per_event_iam_growth(settings, denied):
    from modules.annotation.acceptance_schemas import AcceptanceGroupOut

    ctx = create_settlement_context(settings)
    grant(ctx, "view_settlement_invoice", "view_acceptance")
    grant_finance(ctx.person, "invoice")
    # Invoice status is unrelated to the event's handoff result.
    grant_operation(ctx.person, "iam.fin_invoice_status_view", effect="deny")
    if denied:
        grant_operation(ctx.person, "iam.fin_invoice_handoff_status_view", effect="deny")
    group = AcceptanceApprovalGroup.objects.create(
        customer=ctx.project.customer,
        total_amount="0.00",
        approved_by=ctx.actor,
        approved_at=timezone.now(),
        idempotency_key="history-metadata",
        request_hash="test",
    )
    handoff = AcceptanceGroupHandoff.objects.create(group=group, status="READY")
    add_zero_member(group, ctx.project, ctx.actor, 2)

    def event(key):
        AcceptanceGroupHandoffAttempt.objects.create(
            handoff=handoff, actor=ctx.actor, idempotency_key=key, status="READY"
        )

    def read():
        return services.acceptance_group_detail(ctx.actor, group.pk, finance=True)

    event("first")
    one, one_queries = capture_rolled_back(read)
    for index in range(3):
        event(f"next-{index}")
    many, many_queries = capture_rolled_back(read)
    assert len(many["history"]) == 4
    for result in (one, many):
        serialized = AcceptanceGroupOut.model_validate(result).model_dump()
        for item in serialized["history"]:
            assert item["field_access"] == {
                "handoff_status": result["field_access"]["handoff_status"]
            }
            assert item["status"] == (None if denied else "READY")
    assert len(many_queries) <= len(one_queries)
    print(f"History IAM lookups (denied={denied}): {len(one_queries)} -> {len(many_queries)}")
    ordinary = services.acceptance_group_detail(ctx.actor, group.pk)
    assert all(item["status"] == "READY" for item in ordinary["history"])


def test_historical_mixed_invoice_zero_members_do_not_add_read_iam_lookups():
    from django.contrib.auth import get_user_model

    client, _, project, _, group, _, body = approved_group(second_amount="0.00")
    actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])

    from tests.legacy_invoice_helpers import seed_invoice

    invoice = seed_invoice(actor, body)

    def command():
        return services.settlement_invoice_detail(actor, invoice["id"])

    one, one_queries = capture_rolled_back(command)
    assert Decimal(one["amount"]) == group.total_amount
    for sequence in (2, 3, 4):
        add_zero_member(group, project, actor, sequence)
    many, many_queries = capture_rolled_back(command)
    assert many["amount"] == one["amount"]
    print(f"IAM lookups: {len(one_queries)} -> {len(many_queries)}")
    assert len(many_queries) <= len(one_queries), (len(one_queries), len(many_queries))


def test_denied_cash_association_also_hides_nested_navigation(settings):
    from modules.annotation.use_cases.finance_projection import FinanceProjection

    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "cash")
    grant_operation(ctx.person, "iam.fin_cash_finance_approval_id_view", effect="deny")
    output = FinanceProjection(ctx.actor).row(
        "cash",
        {
            "id": "allocation",
            "finance_approval_id": 12345,
            "object_key": "finance-approval/12345",
            "business": {
                "kind": "FINANCE_APPROVAL",
                "label": "Permitted label",
                "detail_path": "/finance/approvals/records/12345",
            },
        },
    )
    assert output["business"]["detail_path"] is None
    assert output["business"]["field_access"]["detail_path"]["read"] == "hidden"
