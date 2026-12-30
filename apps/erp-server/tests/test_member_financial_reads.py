from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)
from tests.test_granular_settlement import facts
from tests.test_operating_weekly_reports import add_actual_week_source, http_client
from tests.test_project_cost_profit import costs as costs

from modules.annotation import services
from modules.annotation.models import (
    AcceptanceBatch,
    OperatingWeeklyReport,
    Project,
    ProjectRoleAssignment,
)

pytestmark = pytest.mark.django_db
BASE = "/api/v1/annotation-projects"


@pytest.fixture
def member(costs, settings):
    pm, _, project, config, report = costs
    qa, person = create_ready_actor(settings, suffix="amount-qa")
    activate_granular_permissions()
    ProjectRoleAssignment.objects.create(project=project, person=person, role="QA")
    config.table_url = "https://example.com/private-project-cost-table"
    config.save(update_fields=["table_url"])
    batch = AcceptanceBatch.objects.create(
        project=project, sequence=1, title="验收一期", amount="100.00", recorded_by=pm
    )
    invoice, _, _, _ = facts(SimpleNamespace(project=project, actor=pm, batch=batch))
    report.refresh_from_db()
    services.recalculate_operating_report(report.pk, report.desired_version)
    report.refresh_from_db()
    return SimpleNamespace(
        pm=pm,
        qa=qa,
        person=person,
        project=project,
        report=report,
        invoice=invoice,
        client=http_client(qa),
    )


def allow(ctx, project, *actions, weekly=True):
    editor = services.project_member_permissions(ctx.pm, project.pk)
    services.update_project_member_permissions(
        ctx.pm,
        project.pk,
        {
            "version": editor["version"],
            "defaults": {"PA": [], "QA": ["weekly_read"] if weekly else []},
            "members": [
                {"person_id": ctx.person.pk, "overrides": {action: True for action in actions}}
            ],
        },
    )


def read(ctx, path, **query):
    response = ctx.client.get(BASE + path, query)
    assert response.status_code == 200, response.content
    return response.json()


def summary(ctx, project):
    return read(ctx, f"/projects/{project.pk}/member-financial-summary")


def test_default_cash_grants_follow_current_project_pm(member, settings):
    member.pm.is_superuser = False
    member.pm.save(update_fields=["is_superuser"])
    grant_operation(member.project.pm, "annotation.delegate_project_member_invoice", "self")
    item = summary(member, member.project)
    assert Decimal(item["invoiced_amount"]) == Decimal("80")
    assert item["received_amount"] is None
    assert member.client.get(BASE + "/cash-journal").status_code in {403, 404}
    _, next_pm = create_ready_actor(settings, suffix="new-cash-pm")
    grant_operation(next_pm, "annotation.delegate_project_member_receipt", "self")
    Project.objects.filter(pk=member.project.pk).update(pm=next_pm)
    switched = summary(member, member.project)
    assert switched["invoiced_amount"] is None
    assert Decimal(switched["received_amount"]) == Decimal("10")
    weekly = read(member, f"/operations/reports/{member.report.pk}")
    assert weekly["financial_summary"]["invoiced_amount"] is None
    assert Decimal(weekly["financial_summary"]["received_amount"]) == Decimal("10")


def test_assignment_opens_read_only_reporting_and_progress_without_amounts(member):
    ctx = member
    allow(ctx, ctx.project)
    caps = read(ctx, "/operations/capabilities")
    assert caps["can_view"] and not caps["can_submit"] and not caps["can_comment"]
    assert not caps["can_view_cash"] and not caps["is_finance"]
    projects = read(ctx, "/operations/projects")["items"]
    assert [row["id"] for row in projects] == [ctx.project.pk]
    row = read(ctx, f"/operations/reports/{ctx.report.pk}")
    assert row["automatic_quantity"] is not None
    assert not row["can_edit"] and not row["can_comment"]
    assert all(
        row[key] is None for key in ("output_value", "total_cost", "profit", "profit_margin")
    )
    assert not row["calculation_detail"]["source_url"]
    assert all(line["unit_price"] is None for line in row["calculation_detail"]["rows"])
    item = summary(ctx, ctx.project)
    assert item["invoice_status"] == "PARTIAL" and item["receipt_status"] == "PARTIAL"
    assert (item["quote_unit_price"], item["invoiced_amount"], item["received_amount"]) == (
        None,
        None,
        None,
    )
    cost = read(ctx, f"/projects/{ctx.project.pk}/cost-profit")
    assert not cost["rows"] and all(not metric["permitted"] for metric in cost["totals"].values())
    assert (
        ctx.client.patch(
            f"{BASE}/operations/reports/{ctx.report.pk}",
            {"version": 1, "remarks": "修改"},
            content_type="application/json",
        ).status_code
        == 403
    )


def test_partial_standing_write_grant_cannot_use_member_read_as_its_prerequisite(member):
    ctx = member
    for code in ("submit_operating_reports", "comment_operating_reports"):
        grant_operation(ctx.person, "annotation." + code)
    row = read(ctx, f"/operations/reports/{ctx.report.pk}")
    assert not row["can_edit"] and not row["can_comment"]
    for path, payload in (
        ("", {"version": 1, "remarks": "修改"}),
        ("/comment", {"version": 0, "comment": "批注"}),
    ):
        response = ctx.client.patch(
            f"{BASE}/operations/reports/{ctx.report.pk}{path}",
            payload,
            content_type="application/json",
        )
        assert response.status_code in {403, 404}


def test_disabled_weekly_read_preserves_only_the_separately_granted_amount(member):
    ctx = member
    allow(ctx, ctx.project, "cost", weekly=False)
    assert not read(ctx, "/operations/capabilities")["can_view"]
    assert not read(ctx, "/operations/projects")["items"]
    assert ctx.client.get(f"{BASE}/operations/reports/{ctx.report.pk}").status_code == 404
    dashboard = ctx.client.get(
        f"{BASE}/operations/dashboard/read", {"project_ids": str(ctx.project.pk)}
    )
    assert dashboard.status_code == 403
    cost = read(ctx, f"/projects/{ctx.project.pk}/cost-profit")
    assert cost["totals"]["cost"]["value"] == "262", (cost["amount_permissions"], cost["issues"])
    assert not cost["can_view_details"] and not cost["rows"]


@pytest.mark.parametrize(
    "key,totals,commercial",
    [
        ("quote", (None, None, None), ("10.60", None, None)),
        ("value", ("160", None, None), (None, None, None)),
        ("cost", (None, "262", None), (None, None, None)),
        ("profit", (None, None, "-102"), (None, None, None)),
        ("invoice", (None, None, None), (None, "80", None)),
        ("receipt", (None, None, None), (None, None, "10")),
    ],
)
def test_one_member_grant_discloses_only_its_actual_project_amount(member, key, totals, commercial):
    ctx = member
    allow(ctx, ctx.project, key)
    detail = read(ctx, f"/operations/reports/{ctx.report.pk}")
    assert tuple(detail[k] for k in ("output_value", "total_cost", "profit")) == totals
    assert detail["profit_margin"] is None
    quote, invoice, received = commercial
    assert (detail["lookups"]["unit_price"] is not None) is (quote is not None)
    assert detail["can_view_quote"] is (key == "quote")
    assert detail["calculation_detail"]["can_view_quote"] is (key == "quote")
    for row in detail["calculation_detail"]["rows"]:
        assert (row["unit_price"] is not None) is (quote is not None)
        assert row["hourly_cost"] is None and row["cost"] is None
    assert not detail["calculation_detail"]["source_url"]
    cash = detail["financial_summary"]
    assert cash["accepted_amount"] is None and cash["outstanding_amount"] is None
    assert tuple(
        Decimal(cash[k]) if cash[k] is not None else None
        for k in (
            "invoiced_amount",
            "received_amount",
        )
    ) == tuple(Decimal(v) if v is not None else None for v in (invoice, received))
    item = summary(ctx, ctx.project)
    assert tuple(
        Decimal(item[k]) if item[k] is not None else None
        for k in (
            "quote_unit_price",
            "invoiced_amount",
            "received_amount",
        )
    ) == tuple(Decimal(v) if v is not None else None for v in commercial)
    cost = read(ctx, f"/projects/{ctx.project.pk}/cost-profit")
    assert tuple(cost["totals"][k]["value"] for k in ("value", "cost", "profit")) == totals
    assert not cost["rows"]
    for path in ("/settlement/invoices", "/cash-journal"):
        assert ctx.client.get(BASE + path).status_code in {403, 404}


def test_quote_in_project_a_and_cost_in_project_b_never_combine(member):
    ctx = member
    other = Project.objects.create(
        project_code="MIX-A",
        project_name="仅报价",
        pm=ctx.project.pm,
        customer=ctx.project.customer,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        status=ctx.project.status,
    )
    ProjectRoleAssignment.objects.create(project=other, person=ctx.person, role="QA")
    # Use the quote/report source for A and a cost-only copy of the report in B.
    a, b = ctx.project, other
    add_actual_week_source(ctx.pm, b, ctx.report.week_start)
    report_b = type(ctx.report).objects.get(pk=ctx.report.pk)
    report_b.pk = None
    report_b.project = b
    report_b.idempotency_key = "mixed-cost-report"
    report_b.save(force_insert=True)
    allow(ctx, a, "quote")
    allow(ctx, b, "cost")
    reports = {row["project_id"]: row for row in read(ctx, "/operations/reports")["items"]}
    assert reports[a.pk]["lookups"]["unit_price"] is not None
    assert reports[a.pk]["total_cost"] is None
    assert reports[b.pk]["lookups"]["unit_price"] is None
    assert reports[b.pk]["total_cost"] == "262"
    query = {"selected_date": str(ctx.report.week_start), "kind": "week"}
    data = read(ctx, "/operations/dashboard/read", **query)
    totals = data["summary"]["totals"]
    assert {key for key, metric in totals.items() if metric["permitted"]} == {"cost"}
    assert all(metric["value"] is None and not metric["complete"] for metric in totals.values())
    assert totals["cost"]["permission_scope"] == "PARTIAL"
    assert totals["cost"]["scope_label"] == "可见小计"
    assert totals["cost"]["subtotal"] == reports[b.pk]["total_cost"]
    assert all(metric.get("subtotal") is None for key, metric in totals.items() if key != "cost")
    assert data["comparison"]["items"] == [] and not data["comparison"]["ranking_permitted"]
    assert data["margin_comparison"]["items"] == []
    assert all(point["cost"] is None for point in data["trend"]["points"])
    compared = read(ctx, "/operations/comparison", mode="custom", **query)
    assert {row["project_id"]: row["cost"] for row in compared["items"]} == {
        a.pk: None,
        b.pk: "262",
    }
    scoped = read(ctx, "/operations/summary", project_ids=str(b.pk), **query)
    assert scoped["totals"]["cost"]["value"] == "262", scoped["totals"]["cost"]
    ProjectRoleAssignment.objects.filter(project=b, person=ctx.person).delete()
    assert ctx.client.get(f"{BASE}/operations/reports/{report_b.pk}").status_code == 404
    assert ctx.client.get(f"{BASE}/projects/{b.pk}/member-financial-summary").status_code == 404


def test_personal_iam_report_scope_still_exposes_assigned_projects_of_other_managers(member):
    ctx = member
    grant_operation(ctx.person, "annotation.view_operating_reports", "self")
    caps = read(ctx, "/operations/capabilities")
    assert caps["scope"] == "member"
    assert [row["id"] for row in read(ctx, "/operations/projects")["items"]] == [ctx.project.pk]


def test_explicit_denies_override_member_paths_and_iam_grants_remain_independent(member):
    ctx = member
    allow(ctx, ctx.project, "quote", "value", "invoice", "receipt")
    for code in ("view_operating_value", "view_quotation", "view_settlement_receipt"):
        grant_operation(ctx.person, "annotation." + code, effect="deny")
    grant_operation(ctx.person, "annotation.view_operating_reports")
    grant_operation(ctx.person, "annotation.view_operating_profit")
    detail = read(ctx, f"/operations/reports/{ctx.report.pk}")
    assert detail["profit"] == "-102" and detail["output_value"] is None
    assert detail["lookups"]["unit_price"] is None
    item = summary(ctx, ctx.project)
    assert item["quote_unit_price"] is None and item["received_amount"] is None
    assert Decimal(item["invoiced_amount"]) == Decimal("80")
    grant_operation(ctx.person, "annotation.view_operating_reports", effect="deny")
    assert ctx.client.get(f"{BASE}/operations/reports/{ctx.report.pk}").status_code == 404


def test_all_amount_grants_do_not_open_original_documents_or_ledger_lines(member):
    ctx = member
    allow(ctx, ctx.project, "quote", "value", "cost", "profit", "invoice", "receipt")
    detail = read(ctx, f"/operations/reports/{ctx.report.pk}")
    assert Decimal(detail["financial_summary"]["outstanding_amount"]) == Decimal("70.00")
    calculation = detail["calculation_detail"]
    assert not calculation["source_url"] and calculation["rows"]
    assert all(row["cost_unit_price"] is None for row in calculation["rows"])
    assert all(row["hourly_cost"] is None for row in calculation["rows"])
    for path in (
        f"/projects/{ctx.project.pk}/quotation-context",
        f"/projects/{ctx.project.pk}/settlement/invoices/{ctx.invoice.pk}",
        f"/projects/{ctx.project.pk}/settlement/receipts",
        f"/operating-sources/{ctx.project.pk}",
        f"/settlement/invoices/{ctx.invoice.pk}",
    ):
        assert ctx.client.get(BASE + path).status_code in {403, 404}


@pytest.mark.parametrize("parent_access", ["hidden", "assigned", "standing"])
def test_weekly_lookups_require_separate_parent_project_read(member, parent_access):
    ctx = member
    parent = ctx.project
    if parent_access != "assigned":
        ProjectRoleAssignment.objects.filter(project=parent, person=ctx.person).delete()
    if parent_access == "standing":
        grant_operation(ctx.person, "annotation.view_project")
    child = Project.objects.create(
        project_code="CHILD",
        project_name="可见子项目",
        project_type="SUBPROJECT",
        parent=parent,
        pm=parent.pm,
        customer=parent.customer,
        is_legacy=False,
        status=parent.status,
    )
    ProjectRoleAssignment.objects.create(project=child, person=ctx.person, role="QA")
    report = OperatingWeeklyReport.objects.create(
        project=child,
        week_start=ctx.report.week_start,
        created_by=ctx.pm,
        first_submitted_at=ctx.report.first_submitted_at,
        idempotency_key="child-week",
    )
    preview_week = report.week_start + timedelta(weeks=1)
    add_actual_week_source(ctx.pm, child, preview_week)
    data = [
        read(ctx, "/operations/reports", project_id=child.pk)["items"][0],
        read(ctx, f"/operations/reports/{report.pk}"),
        read(
            ctx,
            "/operations/unsubmitted",
            project_id=child.pk,
            start=preview_week,
            end=preview_week,
        )["items"][0],
        read(ctx, f"/operations/projects/{child.pk}/weeks/{preview_week}"),
    ]
    for row in data:
        lookups = row["lookups"]
        assert (lookups["main_project_id"], lookups["main_project_name"]) == (
            (None, None) if parent_access == "hidden" else (parent.pk, parent.project_name)
        )


@pytest.mark.parametrize("with_quote", [False, True])
def test_individual_output_amounts_require_quote_when_rows_include_billable_quantity(
    member, with_quote
):
    ctx = member
    services.update_operating_report(
        ctx.pm, ctx.report.pk, {"version": ctx.report.version, "checked_quantity": ""}
    )
    ctx.report.refresh_from_db()
    services.recalculate_operating_report(ctx.report.pk, ctx.report.desired_version)
    allow(ctx, ctx.project, *(("value", "quote") if with_quote else ("value",)))
    report = read(ctx, f"/operations/reports/{ctx.report.pk}")
    assert report["output_value"] is not None
    rows = report["calculation_detail"]["rows"]
    assert rows and all(Decimal(row["quantity"]) == 8 for row in rows)
    assert all((row["value"] is not None) is with_quote for row in rows)


def test_payroll_qualification_with_only_delegated_cost_cannot_read_individual_pay(member):
    ctx = member
    allow(ctx, ctx.project, "cost")
    # Even with the standalone detail grant, delegated-only cost access cannot read personnel rows.
    grant_operation(ctx.person, "annotation.view_project_cost_details", "all")
    cost = read(ctx, f"/projects/{ctx.project.pk}/cost-profit")
    assert cost["totals"]["cost"]["value"] == "262"
    assert not cost["can_view_details"] and not cost["rows"] and cost["row_count"] == 0


@pytest.mark.parametrize("veto", ["none", "quote", "value", "invoice", "receipt"])
def test_settlement_summary_respects_scoped_amount_veto_in_every_projection(member, veto):
    from modules.annotation.models.acceptance import AcceptanceEvent

    ctx = member
    project = ctx.project
    Project.objects.filter(pk=project.pk).update(commercial_workflow_version=2)
    batch = project.acceptance_batches.get()
    batch.status = "ACCEPTED"
    batch.material_url = "https://example.com/amount-original"
    batch.save(update_fields=["status", "material_url"])
    AcceptanceEvent.objects.create(
        batch=batch, action="changed", recorded_by=ctx.pm, after={"invoiced_amount": "80.00"}
    )
    for code in (
        "view_project",
        "view_settlement_summary",
        "view_acceptance",
        "view_acceptance_history",
        "view_settlement_invoice",
        "view_settlement_receipt",
        "view_settlement_receivable",
    ):
        grant_operation(ctx.person, "annotation." + code)
    codes = {
        "quote": "view_quotation",
        "value": "view_operating_value",
        "invoice": "view_settlement_invoice",
        "receipt": "view_settlement_receipt",
    }
    if veto in codes:
        grant_operation(ctx.person, "annotation." + codes[veto], effect="deny")
    data = read(ctx, f"/projects/{project.pk}/settlement-summary")
    row = data["batches"][0]
    assert (data["acceptance_source"]["unit_price"] is None) is (veto == "quote")
    assert (data["accepted_amount"] is None) is (veto == "value")
    assert (row["amount"] is None) is (veto == "value")
    for target in (data, row):
        assert (target["invoiced_amount"] is None) is (veto == "invoice")
        assert (target["received_amount"] is None) is (veto == "receipt")
        assert (target["outstanding_amount"] is None) is (veto in {"invoice", "receipt"})
        assert (target["overdue_amount"] is None) is (veto in {"invoice", "receipt"})
    assert (data["unallocated_amount"] is None) is (veto == "receipt")
    assert bool(row["material_url"]) is (veto == "none")
    assert bool(row["revisions"]) is (veto == "none")
