"""End-to-end tests for Feishu historical weekly operating report import."""

from __future__ import annotations

import csv
import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from django.core.management import call_command
from django.utils import timezone
from tests.granular_helpers import attach_company_fixture, create_ready_actor

from modules.annotation.models import (
    Customer,
    HistoricalProjectImportBatch,
    OperatingReportEvent,
    OperatingWeeklyReport,
    Project,
    ProjectOrigin,
    ProjectOutputConfiguration,
    ProjectOutputSyncJob,
    ProjectQuote,
    ProjectType,
    ProjectWorkItem,
)
from modules.annotation.use_cases.feishu_historical_output_import import (
    HISTORICAL_LOGICAL_SOURCE_ID,
)
from modules.annotation.use_cases.feishu_historical_weekly_report_import import (
    apply_historical_weekly_report_plan,
    build_historical_weekly_report_plan,
    parse_feishu_datetime,
    parse_weekly_decimal,
    write_historical_weekly_report_reports,
)
from modules.audit.models import BusinessOperation
from modules.hr.models import Person
from modules.iam.models import BusinessPermissionCutover, FeishuIdentity
from modules.organization.models import CompanyCalendarDay
from modules.organization.services import sole_calendar_company_id

pytestmark = pytest.mark.django_db

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _ms(year: int, month: int, day: int, hour: int = 0) -> int:
    return int(datetime(year, month, day, hour, 0, tzinfo=SHANGHAI).timestamp() * 1000)


def _formula_ts(ms_value: int) -> dict:
    return {"type": 5, "value": [ms_value]}


def _rich_text(text: str) -> list[dict]:
    return [{"text": text, "type": "text"}]


@pytest.fixture
def weekly_env(settings):
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    admin, admin_person = create_ready_actor(settings, suffix="hist-wk-admin")
    admin.is_superuser = True
    admin.save(update_fields=["is_superuser"])
    attach_company_fixture(admin_person)

    pm_user, pm_person = create_ready_actor(settings, suffix="hist-wk-pm")
    pm_person.name = "周报项目经理"
    pm_person.employee_no = "MCE9001001"
    pm_person.save(update_fields=["name", "employee_no"])
    FeishuIdentity.objects.filter(user=pm_user).update(employee_no="MCE9001001", is_active=True)
    if not FeishuIdentity.objects.filter(user=pm_user, is_active=True).exists():
        FeishuIdentity.objects.create(
            user=pm_user,
            app_id="cli_test",
            tenant_key="tenant_test",
            open_id="ou_hist_wk_pm",
            employee_no="MCE9001001",
            is_active=True,
        )

    pm_no_iam = Person.objects.create(
        employee_no="MCE9001002",
        name="无账号PM",
        person_type="INTERNAL",
        employment_status="EMPLOYED",
        status="ACTIVE",
    )

    company_id = sole_calendar_company_id()
    assert company_id is not None
    # Seed 2026-07-31..2026-08-20 company calendar days so weekly allocation succeeds cleanly.
    start_day = date(2026, 7, 31)
    CompanyCalendarDay.objects.bulk_create(
        [
            CompanyCalendarDay(
                company_id=company_id,
                day=start_day + timedelta(days=offset),
                is_working_day=(start_day + timedelta(days=offset)).weekday() < 5,
                updated_by=admin,
            )
            for offset in range(28)
        ],
        ignore_conflicts=True,
    )

    customer = Customer.objects.create(
        customer_code="KH009001",
        customer_name="周报测试客户",
        project_prefix="ZBT",
        status="ACTIVE",
    )

    proj_a = Project.objects.create(
        project_code="ZBT20260701001",
        project_name="测试计件项目A",
        project_origin=ProjectOrigin.HISTORICAL_IMPORT,
        project_type=ProjectType.ORDINARY,
        customer=customer,
        status="OPERATING",
        pm=pm_person,
        started_on=date(2026, 7, 1),
        is_legacy=False,
    )
    ProjectQuote.objects.create(
        project=proj_a,
        round=1,
        source="HISTORICAL_IMPORT",
        status="SUCCEEDED",
        pricing_method="计件",
        unit_price=Decimal("10.60"),
        created_by=admin,
        submitted_by=admin,
        submitted_at=timezone.now(),
        is_legacy=False,
    )
    ProjectOutputConfiguration.objects.create(
        project=proj_a,
        source_status="CONFIGURED",
        logical_source_id=HISTORICAL_LOGICAL_SOURCE_ID,
        version=1,
        locator={"kind": "BASE"},
        updated_by=admin,
    )
    ProjectOutputSyncJob.objects.create(
        project=proj_a,
        actor=admin,
        trigger="BACKFILL",
        logical_source_id=HISTORICAL_LOGICAL_SOURCE_ID,
        source_version=1,
        date_from=date(2026, 7, 31),
        date_to=date(2026, 8, 20),
        status="SUCCEEDED",
        error_count=0,
        deletion_status="VERIFIED",
        frozen_source={"locator": {"kind": "BASE"}},
    )

    proj_b = Project.objects.create(
        project_code="ZBT20260701002",
        project_name="无账号PM项目B",
        project_origin=ProjectOrigin.HISTORICAL_IMPORT,
        project_type=ProjectType.ORDINARY,
        customer=customer,
        status="OPERATING",
        pm=pm_no_iam,
        started_on=date(2026, 7, 1),
        is_legacy=False,
    )

    return {
        "admin": admin,
        "pm_user": pm_user,
        "pm_person": pm_person,
        "proj_a": proj_a,
        "proj_b": proj_b,
    }


def test_parse_helpers_handle_feishu_edge_cases():
    # Huge negative formula timestamp on blank Feishu rows must be rejected cleanly.
    assert parse_feishu_datetime({"type": 5, "value": [-2208988800000000]}) is None
    assert parse_feishu_datetime(None) is None
    parsed = parse_feishu_datetime(_formula_ts(_ms(2026, 7, 31, 0)))
    assert parsed is not None
    assert parsed.date() == date(2026, 7, 31)

    # Numeric helper distinguishes blank, explicit 0, decimal, and rejects negative.
    assert parse_weekly_decimal(None) == (None, True)
    assert parse_weekly_decimal("") == (None, True)
    assert parse_weekly_decimal(0) == ("0", True)
    assert parse_weekly_decimal(0.0) == ("0", True)
    assert parse_weekly_decimal(118.0) == ("118", True)
    assert parse_weekly_decimal(385.95) == ("385.95", True)
    assert parse_weekly_decimal(-1) == (None, False)


def test_historical_weekly_import_end_to_end_calculation_reconciliation_and_protection(
    weekly_env, tmp_path
):
    admin = weekly_env["admin"]
    pm_user = weekly_env["pm_user"]
    pm_person = weekly_env["pm_person"]
    proj_a = weekly_env["proj_a"]
    proj_b = weekly_env["proj_b"]

    # Existing open work items for proj_a week 2026-07-31 should be reconciled DONE.
    reconcile_item = ProjectWorkItem.objects.create(
        project=proj_a,
        kind="OPERATING_RECONCILE",
        source_key=f"operating:{proj_a.pk}:2026-07-31",
        assignee=pm_person,
        title="核对项目周经营数据",
        status="OPEN",
        evidence={"week_start": "2026-07-31", "source": "OUTPUT_FACT"},
    )
    staffing_item = ProjectWorkItem.objects.create(
        project=proj_a,
        kind="OPERATING_STAFFING",
        source_key=f"staffing:{proj_a.pk}:2026-07-31",
        assignee=pm_person,
        title="填写下周上人计划",
        status="OPEN",
        evidence={"week_start": "2026-07-31"},
    )

    # Pre-existing manual report on proj_a week 2026-08-14 must be protected, never overwritten.
    manual_report = OperatingWeeklyReport.objects.create(
        project=proj_a,
        week_start=date(2026, 8, 14),
        checked_quantity="50",
        subsidy="0",
        extra_cost="0",
        deviation="人工填写偏差",
        measures="人工填写措施",
        plan_quantity=None,
        staffing_plan="",
        remarks="",
        pmo_comment="",
        first_submitted_at=timezone.now(),
        created_by=pm_user,
        idempotency_key="manual-submit-key",
        request_digest="a" * 64,
    )

    snapshot = {
        "schema_version": 1,
        "table_id": "tblbAq1J3FVjavgm",
        "source_url": "https://example.invalid/weekly",
        "records": [
            # 1) Blank template row (negative formula timestamp) -> skipped blank_row
            {
                "record_id": "rec_blank",
                "fields": {
                    "WEEK_ID": "WEEK-000001",
                    "开始时间": {"type": 5, "value": [-2208988800000000]},
                },
            },
            # 2) Valid report with checked_quantity=100, subsidy=10, extra_cost=5, PMO comment
            {
                "record_id": "rec_a_w1",
                "fields": {
                    "WEEK_ID": "WEEK-001001",
                    "开始时间": _formula_ts(_ms(2026, 7, 31)),
                    "提交日期": _ms(2026, 8, 6, 18),
                    "项目名称": "测试计件项目A",
                    "核对有效量": 100,
                    "本周项目补贴发生费用（元）": 10,
                    "本周额外成本计算（元）": 5,
                    "关键偏差（人员、质量、交付、亏损维度上存在的问题）": _rich_text(""),
                    "针对性应对措施": _rich_text(""),
                    "下周计划（完成量）": 200,
                    "下周上人计划": _rich_text("增补2人"),
                    "补充备注": _rich_text("历史导入备注"),
                    "批注列（由PMO填写）": _rich_text("PMO已复核"),
                },
            },
            # 3) Duplicate on proj_b 2026-08-07: empty one vs PMO commented one -> keep commented!
            {
                "record_id": "rec_b_w2_empty",
                "fields": {
                    "WEEK_ID": "WEEK-002002",
                    "开始时间": _formula_ts(_ms(2026, 8, 7)),
                    "提交日期": _ms(2026, 8, 13, 18),
                    "项目名称": "无账号PM项目B",
                },
            },
            {
                "record_id": "rec_b_w2_pmo",
                "fields": {
                    "WEEK_ID": "WEEK-002001",
                    "开始时间": _formula_ts(_ms(2026, 8, 7)),
                    "提交日期": _ms(2026, 8, 13, 18),
                    "项目名称": "无账号PM项目B",
                    "核对有效量": 0,
                    "批注列（由PMO填写）": _rich_text("无有效产出"),
                },
            },
            # 4) Collides with pre-existing manual report on proj_a 2026-08-14 -> protected!
            {
                "record_id": "rec_a_w3_protected",
                "fields": {
                    "WEEK_ID": "WEEK-003001",
                    "开始时间": _formula_ts(_ms(2026, 8, 14)),
                    "提交日期": _ms(2026, 8, 20, 18),
                    "项目名称": "测试计件项目A",
                    "核对有效量": 999,
                },
            },
            # 5) Unmatched project -> exported to unmatched_project_rows.csv
            {
                "record_id": "rec_unmatched",
                "fields": {
                    "WEEK_ID": "WEEK-004001",
                    "开始时间": _formula_ts(_ms(2026, 8, 7)),
                    "提交日期": _ms(2026, 8, 13, 18),
                    "项目名称": "不存在的历史项目",
                },
            },
        ],
    }

    plan = build_historical_weekly_report_plan(
        snapshot,
        fallback_actor_id=admin.pk,
        as_of=datetime(2026, 12, 7, 12, 0, tzinfo=SHANGHAI),
    )
    summary = plan.summary()
    assert summary["raw_total"] == 6
    assert summary["ready_to_create"] == 2
    assert summary["unmatched_project_row_count"] == 1
    assert summary["protected_report_count"] == 1
    assert summary["skipped_by_reason"] == {"blank_row": 1, "duplicate_project_week": 1}

    report_files = write_historical_weekly_report_reports(plan, tmp_path / "reports")
    with open(report_files["unmatched_project_rows"], encoding="utf-8-sig") as handle:
        unmatched_rows = list(csv.DictReader(handle))
    assert len(unmatched_rows) == 1
    assert unmatched_rows[0]["raw_project_name"] == "不存在的历史项目"

    with open(report_files["protected_reports"], encoding="utf-8-sig") as handle:
        protected_rows = list(csv.DictReader(handle))
    assert len(protected_rows) == 1
    assert protected_rows[0]["existing_report_id"] == str(manual_report.pk)

    applied = apply_historical_weekly_report_plan(
        plan,
        actor=admin,
        idempotency_key="hist-weekly-test-v1",
    )
    assert applied["replayed"] is False
    res = applied["result"]
    assert res["created_reports"] == 2
    assert res["created_events"] == 4  # 2 created + 2 commented
    assert res["calculated_succeeded"] == 2
    assert res["calculated_failed"] == 0
    assert res["reconciled_work_items_done"] == 1
    assert res["reconciled_staffing_done"] == 1

    # Verify proj_a report: PM attribution, exact calculation (100 * 10.60 / 1.06 = 1000; cost = 15)
    rep_a = OperatingWeeklyReport.objects.get(project=proj_a, week_start=date(2026, 7, 31))
    assert rep_a.created_by_id == pm_user.pk
    assert rep_a.checked_quantity == "100"
    assert rep_a.subsidy == "10"
    assert rep_a.extra_cost == "5"
    assert rep_a.deviation == ""
    assert rep_a.measures == ""
    assert rep_a.plan_quantity == "200"
    assert rep_a.staffing_plan == "增补2人"
    assert rep_a.pmo_comment == "PMO已复核"
    assert rep_a.comment_version == 1
    assert rep_a.calculation_status == "SUCCEEDED"
    assert rep_a.calculation_version == 1
    assert Decimal(rep_a.result["output_value"]) == Decimal("1000")
    assert Decimal(rep_a.result["total_cost"]) == Decimal("15")
    assert Decimal(rep_a.result["profit"]) == Decimal("985")
    assert rep_a.result["issues"] == []

    # Verify proj_b report: fallback actor, explicit checked_quantity="0", kept PMO commented dup
    rep_b = OperatingWeeklyReport.objects.get(project=proj_b, week_start=date(2026, 8, 7))
    assert rep_b.created_by_id == admin.pk
    assert rep_b.idempotency_key == "hist-weekly:rec_b_w2_pmo"
    assert rep_b.checked_quantity == "0"
    assert rep_b.subsidy == "0"
    assert rep_b.extra_cost == "0"
    assert rep_b.plan_quantity is None
    assert rep_b.pmo_comment == "无有效产出"

    # Existing manual report untouched
    manual_report.refresh_from_db()
    assert manual_report.checked_quantity == "50"
    assert manual_report.deviation == "人工填写偏差"

    # Existing work items reconciled DONE, and NO brand-new work item created for proj_b!
    reconcile_item.refresh_from_db()
    staffing_item.refresh_from_db()
    assert reconcile_item.status == "DONE"
    assert reconcile_item.evidence["report_id"] == rep_a.pk
    assert staffing_item.status == "DONE"
    assert not ProjectWorkItem.objects.filter(
        source_key=f"operating:{proj_b.pk}:2026-08-07"
    ).exists()

    # Events & Audit verified
    assert OperatingReportEvent.objects.filter(report=rep_a).count() == 2
    assert BusinessOperation.objects.filter(
        action="historical_weekly_import.confirmed",
        object_type="historical_weekly_import_batch",
    ).exists()

    # Idempotent replay with same key + same snapshot
    replayed = apply_historical_weekly_report_plan(
        plan,
        actor=admin,
        idempotency_key="hist-weekly-test-v1",
    )
    assert replayed["replayed"] is True
    assert replayed["batch_id"] == applied["batch_id"]
    assert OperatingWeeklyReport.objects.count() == 3

    # Same key with different fingerprint must fail
    other_snapshot = {**snapshot, "records": snapshot["records"][:2]}
    other_plan = build_historical_weekly_report_plan(other_snapshot, fallback_actor_id=admin.pk)
    with pytest.raises(ValueError, match="different weekly report snapshot"):
        apply_historical_weekly_report_plan(
            other_plan,
            actor=admin,
            idempotency_key="hist-weekly-test-v1",
        )


def test_management_command_dry_run_and_apply(weekly_env, tmp_path, capsys):
    admin = weekly_env["admin"]
    snapshot_file = tmp_path / "weekly_snapshot.json"
    snapshot_file.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "table_id": "tblbAq1J3FVjavgm",
                "records": [
                    {
                        "record_id": "rec_cli_1",
                        "fields": {
                            "WEEK_ID": "WEEK-009001",
                            "开始时间": _formula_ts(_ms(2026, 8, 7)),
                            "提交日期": _ms(2026, 8, 13, 18),
                            "项目名称": "测试计件项目A",
                            "核对有效量": 50,
                        },
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    call_command(
        "import_feishu_historical_weekly_reports",
        "--snapshot-file",
        str(snapshot_file),
        "--report-dir",
        str(tmp_path / "cli_reports"),
        "--actor-user-id",
        str(admin.pk),
    )
    dry_out = json.loads(capsys.readouterr().out)
    assert dry_out["mode"] == "dry_run"
    assert dry_out["summary"]["ready_to_create"] == 1
    assert OperatingWeeklyReport.objects.count() == 0

    call_command(
        "import_feishu_historical_weekly_reports",
        "--snapshot-file",
        str(snapshot_file),
        "--apply",
        "--actor-user-id",
        str(admin.pk),
        "--idempotency-key",
        "hist-weekly-cli-v1",
    )
    apply_out = json.loads(capsys.readouterr().out)
    assert apply_out["mode"] == "apply"
    assert apply_out["replayed"] is False
    assert apply_out["result"]["created_reports"] == 1
    assert HistoricalProjectImportBatch.objects.filter(
        idempotency_key="hist-weekly-cli-v1"
    ).exists()
