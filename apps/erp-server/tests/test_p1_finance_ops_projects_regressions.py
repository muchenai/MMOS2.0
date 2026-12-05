"""P1 regression tests for finance, operations, external people, transfers, and output sync."""

from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)
from tests.granular_settlement_helpers import create_settlement_context
from tests.legacy_cash_helpers import seed_reversed_allocation
from tests.legacy_invoice_helpers import seed_invoice
from tests.test_billing_application_invoices import billing_scenario  # noqa: F401 - pytest fixture
from tests.test_quotation_adjustments import amend, financial_project, invoice_data, post, resolve
from tests.test_settlements import reverse_payload

from modules.annotation import services
from modules.annotation.models import (
    AcceptanceBatch,
    Customer,
    ExternalSourceIdentity,
    ExternalWorkSubject,
    OperatingWeeklyReport,
    PersonnelArrangement,
    Project,
    ProjectMember,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputParticipation,
    ProjectOutputSyncJob,
    ProjectQuote,
    ProjectRequirement,
    QuotationAdjustment,
    QuotationAmendment,
    ReceiptAllocation,
)
from modules.annotation.models.billing_requests import AcceptanceBillingRequest
from modules.annotation.tests.conftest import output_fixture  # noqa: F401 - pytest fixture
from modules.annotation.tests.test_personnel_transfers import (
    TOMORROW,
    decide,
    edit_row,
    release,
    request,
    roster,  # noqa: F401 - pytest fixture
    set_date,
)
from modules.annotation.use_cases.external_inactivity import end_inactive_external_members
from modules.annotation.use_cases.external_output_identity import refresh_external_participation
from modules.annotation.use_cases.output_sync import execute_output_sync
from modules.audit.models import BusinessOperation
from modules.hr.models import Person
from modules.integration.dto.project_tables import ProjectTableRow, ProjectTableSnapshot

pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# H8: Cost-restricted users cannot see MONTHLY_COST_ISSUES or cost-only records
# ---------------------------------------------------------------------------
def test_h8_operating_explanations_redact_cost_issues_and_records(settings):
    ctx = create_settlement_context(settings)
    grant_operation(ctx.person, "annotation.view_project", "all")
    grant_operation(ctx.person, "annotation.view_operating_reports", "all")
    grant_operation(ctx.person, "annotation.view_operating_value", "all")
    grant_operation(ctx.person, "annotation.view_project_output", "all")

    day = date(2026, 12, 4)  # Friday of week 2026-12-04..2026-12-10
    job = ProjectOutputSyncJob.objects.create(
        project=ctx.project,
        actor=ctx.actor,
        logical_source_id="h8-source",
        source_version=1,
        date_from=day,
        date_to=day,
        status="SUCCEEDED",
    )
    fact = ProjectOutputFact.objects.create(
        project=ctx.project,
        last_job=job,
        source_version=1,
        logical_source_id="h8-source",
        source_record_key="h8-row-1",
        business_key="h8-biz-1",
        person_key="h8-person-1",
        employee_no="E-H8-01",
        person_name="涉密成本员工",
        person_type="内部",
        work_type="标注",
        work_date=day,
        attendance_hours="8",
        normalized_fields={"姓名": "涉密成本员工"},
    )
    from modules.annotation.use_cases.operations.numeric_policy import BASELINE

    OperatingWeeklyReport.objects.create(
        project=ctx.project,
        week_start=day,
        created_by=ctx.actor,
        first_submitted_at=timezone.now(),
        calculation_status="SUCCEEDED",
        desired_version=1,
        calculation_version=1,
        result={
            "baseline_version": BASELINE,
            "value_complete": False,
            "cost_complete": False,
            "profit_complete": False,
            "issues": [
                "incomplete:output_date_coverage",
                "missing:monthly_cost_label",
                "missing:external_rate",
                "incomplete:daily_cost",
                "unmapped:scheme_two",
                "incomplete:daily_profit",
            ],
            "calculation_detail": {
                "issues": [
                    {"code": "incomplete:output_date_coverage", "count": 1, "source_ids": []},
                    {"code": "missing:monthly_cost_label", "count": 1, "source_ids": [fact.pk]},
                    {"code": "missing:external_rate", "count": 1, "source_ids": [fact.pk]},
                    {"code": "incomplete:daily_cost", "count": 1, "source_ids": [fact.pk]},
                    {"code": "unmapped:scheme_two", "count": 1, "source_ids": [fact.pk]},
                    {"code": "incomplete:daily_profit", "count": 1, "source_ids": [fact.pk]},
                ]
            },
        },
    )

    restricted = services.operating_explanations(
        ctx.actor, kind="week", selected_date=day, category="incomplete"
    )
    assert restricted["total"] == 1
    item = restricted["items"][0]
    codes = {r["code"] for r in item["reasons"]}
    assert "incomplete:output_date_coverage" in codes
    assert not (
        codes
        & {
            "missing:monthly_cost_label",
            "missing:external_rate",
            "incomplete:daily_cost",
            "unmapped:scheme_two",
            "incomplete:daily_profit",
            "detail:unavailable",
        }
    )
    assert not any(r["records"] for r in item["reasons"])

    # Once cost permission is granted, the cost explanations and records appear.
    grant_operation(ctx.person, "annotation.view_operating_cost", "all")
    full = services.operating_explanations(
        ctx.actor, kind="week", selected_date=day, category="incomplete"
    )
    full_codes = {r["code"] for r in full["items"][0]["reasons"]}
    assert {"missing:monthly_cost_label", "missing:external_rate", "unmapped:scheme_two"} <= (
        full_codes
    )


# ---------------------------------------------------------------------------
# H12: Reversing mixed billing-application invoice reopens ¥0 billing requests
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("billing_scenario", ["zero"], indirect=True)
def test_h12_reversing_mixed_billing_invoice_reopens_zero_request(
    billing_scenario,  # noqa: F811
):
    _, finance, _, payload = billing_scenario
    from tests.test_acceptance_v2 import post as api_post

    created = api_post(
        finance, "/api/v1/annotation-projects/settlement/invoices/from-billing-application", payload
    )
    assert created.status_code == 200, created.content
    invoice_id = created.json()["id"]

    zero_requests = list(
        AcceptanceBillingRequest.objects.filter(
            batch__billing_application_members__application_id=payload["application_id"],
            amount=Decimal("0.00"),
        )
    )
    assert len(zero_requests) == 1
    assert zero_requests[0].status == "COMPLETED"

    reversed_resp = api_post(
        finance,
        f"/api/v1/annotation-projects/settlement/invoices/{invoice_id}/reverse",
        reverse_payload(created.json()["version"]),
    )
    assert reversed_resp.status_code == 200, reversed_resp.content

    zero_requests[0].refresh_from_db()
    assert zero_requests[0].status == "PENDING"
    assert zero_requests[0].completed_at is None
    assert zero_requests[0].completed_by_id is None
    assert BusinessOperation.objects.filter(
        action="acceptance.billing_zero_reopened", object_id=zero_requests[0].pk
    ).exists()


# ---------------------------------------------------------------------------
# H13: INTERNAL_TRANSFER receipt can be allocated and never deadlocks RECONCILE
# ---------------------------------------------------------------------------
def test_h13_internal_transfer_receipt_allocates_and_allows_target_reconcile(settings, tmp_path):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    pmo, _, actor, project, quote, batch, _, _, receipt = financial_project()
    row = amend(pmo, project, quote, batch, "80.00")
    seed_reversed_allocation(actor, receipt["allocations"][0]["id"], reverse_payload())
    target = Project.objects.create(
        project_code="H13-TARGET",
        project_name="H13 转入项目",
        customer=project.customer,
        pm=project.pm,
        requirement=project.requirement,
        is_legacy=False,
        status="OPERATING",
    )
    target.test_invoice_files = {}
    target.test_invoice_actor = actor

    transfer_resp = post(
        pmo,
        f"/api/v1/annotation-projects/quotation-adjustments/{row.pk}/resolve",
        dict(
            version=row.version,
            method="TRANSFER_ADVANCE",
            amount="20.00",
            receipt_id=receipt["id"],
            target_project_id=target.pk,
            reference="H13-TRANSFER",
            evidence_url="https://example.com/h13-transfer",
            reason="客户确认转下一项目预收",
            idempotency_key="h13-transfer",
        ),
    )
    assert transfer_resp.status_code == 200, transfer_resp.content

    transferred = services.settlement_receipts(actor, project_id=target.pk)["items"][0]
    assert transferred["source_kind"] == "INTERNAL_TRANSFER"
    assert transferred["unallocated_amount"] == "20.00"
    assert transferred["can_allocate"] is True

    # Normal BANK_RECEIPT still rejects settlement_allocate_receipt with 409.
    with pytest.raises(HttpError) as bank_exc:
        services.settlement_allocate_receipt(
            actor, receipt["id"], {"version": 1, "allocations": []}
        )
    assert bank_exc.value.status_code == 409

    # Target project creates an invoice & receivable and allocates the transferred advance.
    target_quote = ProjectQuote.objects.create(
        project=target,
        version=1,
        status="APPROVED",
        pricing_method="FIXED",
        unit_price=Decimal("20.00"),
        currency="CNY",
    )
    target_batch = AcceptanceBatch.objects.create(
        project=target,
        sequence=1,
        title="H13 目标批次",
        delivery_scope="首期交付",
        amount=Decimal("20.00"),
        workflow_version=2,
        status="ACCEPTED",
        recorded_by=actor,
    )
    target_invoice = seed_invoice(actor, invoice_data(target, target_batch, "20.00", "h13-target"))
    receivable_id = target_invoice["allocations"][0]["receivable_id"]

    allocated = services.settlement_allocate_receipt(
        actor,
        transferred["id"],
        {
            "version": transferred["version"],
            "allocations": [{"receivable_id": receivable_id, "amount": "20.00"}],
        },
    )
    assert allocated["unallocated_amount"] == "0.00"
    assert allocated["can_allocate"] is False
    assert ReceiptAllocation.objects.filter(
        receipt_id=transferred["id"], receivable_id=receivable_id, status="POSTED"
    ).exists()

    # Target project's QuotationAdjustment RECONCILE now succeeds instead of deadlocking.
    target_amendment = QuotationAmendment.objects.create(
        project=target,
        quote=target_quote,
        base_version=1,
        status="APPLIED",
        before={},
        after={},
        preview_fingerprint="h13-fp",
        reason="核对测试",
        actor=actor,
        idempotency_key="h13-target-amendment",
        request_hash="h13-target-hash",
    )
    target_adj = QuotationAdjustment.objects.create(
        amendment=target_amendment,
        project=target,
        batch=target_batch,
        target_amount=Decimal("20.00"),
        status="OPEN",
        before={},
    )
    reconcile_resp = resolve(pmo, target_adj)
    assert reconcile_resp.status_code == 200, reconcile_resp.content
    target_adj.refresh_from_db()
    assert target_adj.status == "RESOLVED"


# ---------------------------------------------------------------------------
# H14: finance_capabilities aligns with actual create_customer & create_invoice rules
# ---------------------------------------------------------------------------
def test_h14_finance_capabilities_match_actual_customer_and_invoice_field_requirements(settings):
    ctx = create_settlement_context(settings)
    grant_operation(ctx.person, "iam.access_finance")
    grant_operation(ctx.person, "annotation.create_customer", "all")
    # Only customer_name editable (NO customer_full_name / taxpayer_id).
    grant_operation(ctx.person, "iam.fin_customer_customer_name_view", "all")
    grant_operation(ctx.person, "iam.fin_customer_customer_name_edit", "all")

    # Invoice creation: invoice_no/issued_on/invoice_file editable + amount VIEW ONLY (not edit).
    grant_operation(ctx.person, "annotation.view_project", "all")
    grant_operation(ctx.person, "annotation.view_settlement_invoice", "all")
    grant_operation(ctx.person, "annotation.create_settlement_invoice", "all")
    for field in ("invoice_no", "issued_on", "invoice_file"):
        grant_operation(ctx.person, f"iam.fin_invoice_{field}_view", "all")
        grant_operation(ctx.person, f"iam.fin_invoice_{field}_edit", "all")
    grant_operation(ctx.person, "iam.fin_invoice_amount_view", "all")

    caps = services.capabilities(ctx.actor)
    assert caps["operations"]["annotation.create_customer"] is True
    assert caps["operations"]["annotation.create_settlement_invoice"] is True

    # Revoking invoice.amount view disables create_settlement_invoice.
    grant_operation(ctx.person, "iam.fin_invoice_amount_view", "all", effect="deny")
    caps_denied = services.capabilities(ctx.actor)
    assert caps_denied["operations"]["annotation.create_settlement_invoice"] is False


# ---------------------------------------------------------------------------
# H24: External 15-day inactivity exit sets HISTORICAL and handles conflict-resolved joined_at
# ---------------------------------------------------------------------------
def test_h24_external_inactivity_marks_historical_and_exits_conflict_resolved_members(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="h24-pm")
    customer = Customer.objects.create(
        customer_code="H24-CUST", customer_name="H24 客户", status="ACTIVE"
    )
    requirement = ProjectRequirement.objects.create(
        requirement_code="H24-REQ", name="H24 需求", customer=customer
    )
    project = Project.objects.create(
        project_code="H24-PRJ",
        project_name="H24 项目",
        customer=customer,
        requirement=requirement,
        pm=person,
        status="OPERATING",
        is_legacy=False,
    )
    now = timezone.now()
    today = timezone.localdate(now)

    # Part A: Inactive exit marks participation HISTORICAL so re-sync does not resurrect member.
    subject = ExternalWorkSubject.objects.create(
        subject_code="EXT-H24-A",
        display_name="外包甲",
        identity_status=ExternalWorkSubject.IdentityStatus.VERIFIED,
        subject_type=ExternalWorkSubject.SubjectType.PART_TIME_PERSON,
        is_active=True,
    )
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        logical_source_id="h24-src",
        source_version=1,
        date_from=today - timedelta(days=15),
        date_to=today,
        status="SUCCEEDED",
        deletion_status="VERIFIED",
        deletion_evidence={"trial_only": False},
    )
    identity = ExternalSourceIdentity.objects.create(
        project=project,
        logical_source_id="h24-src",
        source_identity_key="ext-h24-a",
        source_name="外包甲",
        external_subject=subject,
    )
    ProjectOutputFact.objects.create(
        project=project,
        last_job=job,
        source_version=1,
        logical_source_id="h24-src",
        source_record_key="r-h24-a",
        business_key="b-h24-a",
        person_key="ext-h24-a",
        person_name="外包甲",
        person_type="外部",
        work_type="标注",
        work_date=today - timedelta(days=16),
        external_subject=subject,
        external_identity=identity,
    )
    ProjectOutputParticipation.objects.create(
        project=project,
        external_subject=subject,
        logical_source_id="h24-src",
        first_work_date=today - timedelta(days=20),
        last_work_date=today - timedelta(days=16),
        relation_review_state=ProjectOutputParticipation.RelationReviewState.NORMAL,
        first_job=job,
        last_job=job,
    )
    member = ProjectMember.objects.create(
        project=project,
        external_subject=subject,
        member_type=ProjectMember.MemberType.EXTERNAL,
        project_role="MEMBER",
        work_type="标注",
        joined_at=now - timedelta(days=25),
        status="ACTIVE",
        name_snapshot="外包甲",
    )

    end_inactive_external_members(project, job)
    member.refresh_from_db()
    assert member.status == "INACTIVE" and member.exited_at is not None
    participation = ProjectOutputParticipation.objects.get(
        project=project, external_subject=subject
    )
    assert participation.relation_review_state == "HISTORICAL"

    # Re-running participation refresh with only the old fact MUST NOT resurrect an ACTIVE member.
    refresh_external_participation(project)
    assert not ProjectMember.objects.filter(
        project=project, external_subject=subject, status="ACTIVE", exited_at__isnull=True
    ).exists()

    # A genuine new output fact AFTER exited_at reactivates membership.
    member.exited_at = now - timedelta(days=2)
    member.save(update_fields=["exited_at"])
    ProjectOutputFact.objects.create(
        project=project,
        last_job=job,
        source_version=1,
        logical_source_id="h24-src",
        source_record_key="r-h24-a-return",
        business_key="b-h24-a-return",
        person_key="ext-h24-a",
        person_name="外包甲",
        person_type="外部",
        work_type="标注",
        work_date=today,
        external_subject=subject,
        external_identity=identity,
    )
    refresh_external_participation(project)
    assert ProjectMember.objects.filter(
        project=project, external_subject=subject, status="ACTIVE", exited_at__isnull=True
    ).exists()

    # Part B: Conflict-resolved member (joined_at > last_work_date) exits after 15d since joined_at,
    # while a recently joined member (joined_at = now - 5d) stays ACTIVE.
    subj_stale = ExternalWorkSubject.objects.create(
        subject_code="EXT-H24-B",
        display_name="外包乙",
        identity_status=ExternalWorkSubject.IdentityStatus.VERIFIED,
        subject_type=ExternalWorkSubject.SubjectType.PART_TIME_PERSON,
        is_active=True,
    )
    subj_fresh = ExternalWorkSubject.objects.create(
        subject_code="EXT-H24-C",
        display_name="外包丙",
        identity_status=ExternalWorkSubject.IdentityStatus.VERIFIED,
        subject_type=ExternalWorkSubject.SubjectType.PART_TIME_PERSON,
        is_active=True,
    )
    for idx, (subj, joined_days_ago) in enumerate([(subj_stale, 16), (subj_fresh, 5)], start=1):
        ProjectOutputFact.objects.create(
            project=project,
            last_job=job,
            source_version=1,
            logical_source_id="h24-src",
            source_record_key=f"r-h24-conflict-{idx}",
            business_key=f"b-h24-conflict-{idx}",
            person_key=f"ext-h24-conflict-{idx}",
            person_name=subj.display_name,
            person_type="外部",
            work_type="标注",
            work_date=today - timedelta(days=20),
            external_subject=subj,
        )
        ProjectMember.objects.create(
            project=project,
            external_subject=subj,
            member_type=ProjectMember.MemberType.EXTERNAL,
            project_role="MEMBER",
            work_type="标注",
            joined_at=now - timedelta(days=joined_days_ago),
            status="ACTIVE",
            name_snapshot=subj.display_name,
        )

    end_inactive_external_members(project, job)
    stale_member = ProjectMember.objects.get(external_subject=subj_stale)
    fresh_member = ProjectMember.objects.get(external_subject=subj_fresh)
    assert stale_member.status == "INACTIVE" and stale_member.exited_at is not None
    assert fresh_member.status == "ACTIVE" and fresh_member.exited_at is None


# ---------------------------------------------------------------------------
# H25: Confirmed TRANSFER can be cancelled or edited after target PM reassignment
# ---------------------------------------------------------------------------
def test_h25_confirmed_transfer_can_be_cancelled_and_edited_after_pm_reassignment(
    roster,  # noqa: F811
    settings,
    monkeypatch,
):
    f = roster
    new_pm, new_pm_person = create_ready_actor(settings, suffix="h25-new-pm")
    for action in ("read", "request", "change", "confirm"):
        grant_operation(new_pm_person, f"annotation.{action}_personnel_schedule", scope="self")

    # Case 1: Reassigned PM can cancel confirmed transfer; old PM is rejected.
    pub = release(f)
    confirmed = decide(f, request(f, pub))
    f.target.pm = new_pm_person
    f.target.save(update_fields=["pm"])

    old_attempt = services.cancel_personnel_transfers(
        f.receiver, request_key="h25-old-cancel", rows=[edit_row(f, confirmed)]
    )[0]
    assert old_attempt["error_code"] == "FORBIDDEN"

    cancelled = services.cancel_personnel_transfers(
        new_pm,
        request_key="h25-new-cancel",
        rows=[edit_row(f, confirmed, represented_pm_id=new_pm_person.pk)],
    )[0]
    assert cancelled["status"] == "SUCCEEDED"
    assert cancelled["result"]["status"] == "CANCELLED"
    stored = PersonnelArrangement.objects.get(pk=confirmed["result"]["arrangement_id"])
    assert stored.status == "CANCELLED"
    assert stored.manager_id == f.receiver_person.pk

    # Case 2: Reassigned PM can edit confirmed transfer and subsequently activate it.
    f.target.pm = f.receiver_person
    f.target.save(update_fields=["pm"])
    req2 = request(f, pub, key="h25-request-2")
    confirmed2 = decide(f, req2, key="h25-decide-2")
    f.target.pm = new_pm_person
    f.target.save(update_fields=["pm"])

    new_date = TOMORROW + timedelta(days=1)
    edited = services.change_personnel_transfers(
        new_pm,
        request_key="h25-new-edit",
        rows=[
            edit_row(
                f,
                confirmed2,
                represented_pm_id=new_pm_person.pk,
                starts_on=new_date.isoformat(),
            )
        ],
    )[0]
    assert edited["status"] == "SUCCEEDED"
    stored2 = PersonnelArrangement.objects.get(pk=confirmed2["result"]["arrangement_id"])
    assert stored2.manager_id == new_pm_person.pk

    set_date(monkeypatch, new_date)
    activated = services.activate_personnel_transfer(stored2.pk, version=edited["version"])
    assert activated["status"] == "ACTIVE"


# ---------------------------------------------------------------------------
# H26: Output sync updates person_id / person_key / business_key when Person appears later
# ---------------------------------------------------------------------------
def test_h26_output_sync_rebinds_fact_when_person_is_created_later(settings):
    from tests.output_person_type_fixtures import ensure_output_person_type_seeds

    from modules.annotation.use_cases import output_sources
    from modules.integration.dto.project_tables import OUTPUT_COLUMNS

    activate_granular_permissions()
    ensure_output_person_type_seeds()
    actor, pm_person = create_ready_actor(settings, suffix="h26-pm")
    grant_operation(pm_person, "annotation.view_project", "all")
    grant_operation(pm_person, "annotation.view_project_output", "all")
    grant_operation(pm_person, "annotation.sync_project_output", "all")

    customer = Customer.objects.create(
        customer_code="H26-CUST", customer_name="H26 客户", status="ACTIVE"
    )
    requirement = ProjectRequirement.objects.create(
        requirement_code="H26-REQ", name="H26 需求", customer=customer
    )
    project = Project.objects.create(
        project_code="H26-PRJ",
        project_name="H26 项目",
        customer=customer,
        requirement=requirement,
        pm=pm_person,
        status="OPERATING",
        is_legacy=False,
    )
    work_day = date(2026, 12, 2)
    locator = {
        "kind": "BASE",
        "document_id": "app-h26",
        "table_id": "tbl-h26",
        "view_id": "vew-h26",
    }
    config = ProjectOutputConfiguration.objects.create(
        project=project,
        logical_source_id="src-h26",
        table_url="https://example.feishu.cn/base/app-h26?table=tbl-h26",
        locator=locator,
        field_mapping={},
        version=1,
        source_status="CONFIGURED",
        updated_by=actor,
    )
    row_values = {
        "项目名称": project.project_name,
        "日期": work_day.isoformat(),
        "工号": "EXT-H26-LATE",
        "姓名": "后建档外包",
        "人员类型": "外包",
        "工作类型": "标注",
        "产出量": "10",
        "有效产出量": "10",
        "出勤工时": "8",
        "确认状态": "已确认",
    }
    snapshot = ProjectTableSnapshot(
        headers=tuple(OUTPUT_COLUMNS),
        rows=(
            ProjectTableRow(
                record_key="rec-h26-1",
                values=row_values,
                source_row=1,
                original_nonempty_columns=tuple(row_values.keys()),
            ),
        ),
        complete=True,
        scope="SOURCE",
        errors=(),
        deletion_verified=True,
    )

    def _run_sync():
        job = ProjectOutputSyncJob.objects.create(
            project=project,
            actor=actor,
            trigger="MANUAL",
            logical_source_id=config.logical_source_id,
            source_version=config.version,
            date_from=work_day,
            date_to=work_day,
            status="QUEUED",
            idempotency_key=uuid4(),
            frozen_source=output_sources._state(config),
        )
        with patch("modules.integration.services.read_project_table_source", return_value=snapshot):
            execute_output_sync(job.pk)
        job.refresh_from_db()
        return job

    # First sync: external Person does not exist yet -> fact is stored with person=None.
    first = _run_sync()
    assert first.status == "SUCCEEDED", (
        first.status,
        getattr(first, "error_code", ""),
        getattr(first, "error_message", ""),
        list(first.row_errors.values("code", "diagnostic_detail")),
    )
    fact = ProjectOutputFact.objects.get(project=project, source_record_key="rec-h26-1")
    assert fact.person_id is None
    initial_person_key = fact.person_key
    initial_business_key = fact.business_key

    # External Person is created later with the exact same employee_no.
    late_person = Person.objects.create(
        employee_no="EXT-H26-LATE",
        name="后建档外包",
        person_type="EXTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
    )

    # Second sync with identical row values MUST detect person/key changes.
    second = _run_sync()
    assert second.status == "SUCCEEDED", (
        second.status,
        getattr(second, "error_code", ""),
        getattr(second, "error_message", ""),
        list(second.row_errors.values("code", "diagnostic_detail")),
    )
    assert second.updated_count == 1
    fact.refresh_from_db()
    assert fact.person_id == late_person.pk
    assert fact.person_key != initial_person_key
    assert fact.business_key != initial_business_key
