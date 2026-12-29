"""End-to-end tests for Feishu historical internal/external output import."""

from __future__ import annotations

import csv
import json
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from django.core.management import call_command
from django.utils import timezone
from tests.granular_helpers import attach_company_fixture, create_ready_actor
from tests.output_person_type_fixtures import ensure_output_person_type_seeds

from modules.annotation import services
from modules.annotation.models import (
    Customer,
    ExternalSourceIdentity,
    ExternalWorkSubject,
    HistoricalProjectImportBatch,
    Project,
    ProjectMember,
    ProjectOrigin,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputParticipation,
    ProjectOutputSyncJob,
    ProjectType,
)
from modules.annotation.use_cases.feishu_historical_output_import import (
    HISTORICAL_LOGICAL_SOURCE_ID,
    apply_historical_output_plan,
    build_historical_output_plan,
    write_historical_output_reports,
)
from modules.audit.models import BusinessOperation
from modules.hr.models import Person
from modules.iam.models import BusinessPermissionCutover, FeishuIdentity

pytestmark = pytest.mark.django_db

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _ms(year: int, month: int, day: int) -> int:
    return int(datetime(year, month, day, 0, 0, tzinfo=SHANGHAI).timestamp() * 1000)


def _formula_text(text: str) -> dict:
    return {"type": 1, "value": [{"text": text, "type": "text"}]}


def _rich_text(text: str) -> list[dict]:
    return [{"text": text, "type": "text"}]


@pytest.fixture
def output_env(settings):
    ensure_output_person_type_seeds()
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    admin, admin_person = create_ready_actor(settings, suffix="hist-out-admin")
    admin_person.name = "导入超管"
    admin_person.save(update_fields=["name"])
    admin.is_superuser = True
    admin.save(update_fields=["is_superuser"])
    attach_company_fixture(admin_person)

    customer = Customer.objects.create(
        customer_code="KH000101",
        customer_name="字节测试",
        project_prefix="ZJT",
        status="ACTIVE",
    )

    p_emp = Person.objects.create(
        employee_no="MCE0001001",
        name="张标注",
        person_type="INTERNAL",
        employment_status="EMPLOYED",
        status="ACTIVE",
    )
    p_lookup = Person.objects.create(
        employee_no="MCE0001002",
        name="李质检",
        person_type="INTERNAL",
        employment_status="EMPLOYED",
        status="ACTIVE",
    )
    p_unique = Person.objects.create(
        employee_no="MCE0001003",
        name="王唯一",
        person_type="INTERNAL",
        employment_status="LEFT",
        status="INACTIVE",
    )
    # Duplicate internal name for ambiguity test
    Person.objects.create(
        employee_no="MCE0001004",
        name="陈重名",
        person_type="INTERNAL",
        employment_status="EMPLOYED",
        status="ACTIVE",
    )
    Person.objects.create(
        employee_no="MCE0001005",
        name="陈重名",
        person_type="INTERNAL",
        employment_status="EMPLOYED",
        status="ACTIVE",
    )

    mixed_project = Project.objects.create(
        project_code="ZJT20260101001",
        project_name="混合主项目",
        project_origin=ProjectOrigin.HISTORICAL_IMPORT,
        project_type=ProjectType.ORDINARY,
        customer=customer,
        status="OPERATING",
        pm=admin_person,
        started_on=date(2026, 1, 1),
        is_legacy=False,
    )
    child_project = Project.objects.create(
        project_code="ZJT20260101002",
        project_name="混合子任务A",
        project_origin=ProjectOrigin.HISTORICAL_IMPORT,
        project_type=ProjectType.SUBPROJECT,
        parent=mixed_project,
        customer=customer,
        status="OPERATING",
        pm=admin_person,
        started_on=date(2026, 1, 1),
        is_legacy=False,
    )
    trial_project = Project.objects.create(
        project_code="ZJT20260201001",
        project_name="试标测试项目",
        project_origin=ProjectOrigin.HISTORICAL_IMPORT,
        project_type=ProjectType.ORDINARY,
        customer=customer,
        status="TRIAL",
        pm=admin_person,
        started_on=date(2026, 2, 1),
        is_legacy=False,
    )
    protected_project = Project.objects.create(
        project_code="ZJT20260301001",
        project_name="已有实时配置项目",
        project_origin=ProjectOrigin.HISTORICAL_IMPORT,
        project_type=ProjectType.ORDINARY,
        customer=customer,
        status="OPERATING",
        pm=admin_person,
        started_on=date(2026, 3, 1),
        is_legacy=False,
    )
    ProjectOutputConfiguration.objects.create(
        project=protected_project,
        table_url="https://example.feishu.cn/sheets/live",
        version=2,
        updated_by=admin,
        kind="FEISHU",
        source_status="CONFIGURED",
        logical_source_id="live-source-existing",
        locator={"kind": "SHEETS", "document_id": "doc1", "table_id": "sheet1"},
        validated_at=timezone.now(),
    )

    return {
        "admin": admin,
        "admin_person": admin_person,
        "p_emp": p_emp,
        "p_lookup": p_lookup,
        "p_unique": p_unique,
        "mixed_project": mixed_project,
        "child_project": child_project,
        "trial_project": trial_project,
        "protected_project": protected_project,
    }


def _sample_snapshot() -> dict:
    return {
        "schema_version": 1,
        "fetched_at": "2026-12-07T03:00:00+00:00",
        "app_token": "UvQjbxGtSaTvf9sNUppcunlEnyg",
        "internal_table_id": "tblklYzPfP8dZCs3",
        "external_table_id": "tblC9JSNRNBvCsMD",
        "internal_records": [
            # 1. Valid internal matched by 员工编号, matches child subproject, float accuracy >6 dp
            {
                "record_id": "rec_int_1",
                "fields": {
                    "项目编号": _formula_text("ZJT20260101001"),
                    "项目名称": "混合主项目",
                    "日期": _ms(2026, 5, 10),
                    "姓名": _rich_text("张标注"),
                    "员工编号": _rich_text("MCE0001001"),
                    "子项目（如有填写）": _rich_text("混合子任务A"),
                    "工作类型": "项目助理",
                    "出勤工时": 8,
                    "项目结算工时": 7.5,
                    "目标产量": 100,
                    "产出量（实际）": 120,
                    "有效产出量": 115,
                    "被抽检量": 20,
                    "返修量": 2,
                    "准确率": 0.9583333333333334,
                    "优秀绩效": 50,
                    "备注": _rich_text("表现优秀"),
                },
            },
            # 2. Internal matched via Lookup 编号, blank work_type, 0 hours, free-text subtask
            {
                "record_id": "rec_int_2",
                "fields": {
                    "项目编号": _formula_text("ZJT20260101001"),
                    "项目名称": "混合主项目",
                    "日期": _ms(2026, 5, 11),
                    "姓名": _rich_text("李质检"),
                    "员工编号": None,
                    "编号": _formula_text("MCE0001002"),
                    "子项目（如有填写）": _rich_text("金融类专家质检"),
                    "工作类型": None,
                    "出勤工时": 0,
                    "产出量（实际）": 40,
                    "有效产出量": 38,
                },
            },
            # 3. Valid internal matched by unique name, null attendance_hours (LEFT person)
            {
                "record_id": "rec_int_3",
                "fields": {
                    "项目编号": _formula_text("ZJT20260101001"),
                    "项目名称": "混合主项目",
                    "日期": _ms(2026, 5, 12),
                    "姓名": _rich_text("王唯一"),
                    "员工编号": _rich_text("0"),
                    "工作类型": "标注",
                    "出勤工时": None,
                    "产出量（实际）": 50,
                    "有效产出量": 50,
                },
            },
            # 4. Duplicate record_id -> skipped cleanly
            {
                "record_id": "rec_int_3",
                "fields": {
                    "项目编号": _formula_text("ZJT20260101001"),
                    "项目名称": "混合主项目",
                    "日期": _ms(2026, 5, 12),
                    "姓名": _rich_text("王唯一"),
                    "员工编号": _rich_text("0"),
                    "工作类型": "标注",
                    "出勤工时": None,
                    "产出量（实际）": 50,
                    "有效产出量": 50,
                },
            },
            # 5. TRIAL project: one 试标 row + one non-试标 标注 row
            {
                "record_id": "rec_int_trial_1",
                "fields": {
                    "项目编号": _formula_text("ZJT20260201001"),
                    "项目名称": "试标测试项目",
                    "日期": _ms(2026, 5, 15),
                    "姓名": _rich_text("张标注"),
                    "员工编号": _rich_text("MCE0001001"),
                    "工作类型": "试标",
                    "出勤工时": 4,
                    "产出量（实际）": 30,
                    "有效产出量": 30,
                },
            },
            {
                "record_id": "rec_int_trial_2",
                "fields": {
                    "项目编号": _formula_text("ZJT20260201001"),
                    "项目名称": "试标测试项目",
                    "日期": _ms(2026, 5, 16),
                    "姓名": _rich_text("李质检"),
                    "员工编号": _rich_text("MCE0001002"),
                    "工作类型": "标注",
                    "出勤工时": 8,
                    "产出量（实际）": 80,
                    "有效产出量": 80,
                },
            },
            # 6. Protected live project -> skipped, existing config untouched
            {
                "record_id": "rec_int_protected",
                "fields": {
                    "项目编号": _formula_text("ZJT20260301001"),
                    "项目名称": "已有实时配置项目",
                    "日期": _ms(2026, 5, 16),
                    "姓名": _rich_text("张标注"),
                    "员工编号": _rich_text("MCE0001001"),
                    "工作类型": "标注",
                    "出勤工时": 8,
                    "产出量（实际）": 100,
                },
            },
            # 7. Unmatched project -> unmatched_project_rows
            {
                "record_id": "rec_int_unmatched_proj",
                "fields": {
                    "项目编号": _formula_text("NO_SUCH_CODE"),
                    "项目名称": "未导入项目",
                    "日期": _ms(2026, 5, 16),
                    "姓名": _rich_text("张标注"),
                    "员工编号": _rich_text("MCE0001001"),
                    "工作类型": "标注",
                    "出勤工时": 8,
                    "产出量（实际）": 10,
                },
            },
            # 8. Ambiguous concatenated Lookup IDs -> skipped_rows
            {
                "record_id": "rec_int_ambig",
                "fields": {
                    "项目编号": _formula_text("ZJT20260101001"),
                    "项目名称": "混合主项目",
                    "日期": _ms(2026, 5, 16),
                    "姓名": _rich_text("陈重名"),
                    "员工编号": None,
                    "编号": _formula_text("MCE0001004MCE0001005"),
                    "工作类型": "标注",
                    "出勤工时": 8,
                    "产出量（实际）": 10,
                },
            },
            # 9. Missing date -> skipped_rows
            {
                "record_id": "rec_int_bad_date",
                "fields": {
                    "项目编号": _formula_text("ZJT20260101001"),
                    "项目名称": "混合主项目",
                    "日期": None,
                    "姓名": _rich_text("张标注"),
                    "员工编号": _rich_text("MCE0001001"),
                    "工作类型": "标注",
                    "出勤工时": 8,
                },
            },
        ],
        "external_records": [
            # 1. External with BOTH 产出量 and 质检通过量, null attendance_hours
            {
                "record_id": "rec_ext_1",
                "fields": {
                    "项目编号": _formula_text("ZJT20260101001"),
                    "项目名称": "混合主项目",
                    "日期": _ms(2026, 5, 10),
                    "姓名": _rich_text("外包张三"),
                    "人员类型": "兼职",
                    "工作类型": "标注",
                    "出勤工时": None,
                    "产出量": 60,
                    "质检通过量": 55,
                    "试标成本": 120.5,
                },
            },
            # 2. External with BLANK 产出量 and NON-NULL 质检通过量 (Plan A backfill!)
            {
                "record_id": "rec_ext_2",
                "fields": {
                    "项目编号": _formula_text("ZJT20260101001"),
                    "项目名称": "混合主项目",
                    "日期": _ms(2026, 5, 11),
                    "姓名": _rich_text("外包张三"),
                    "人员类型": "兼职",
                    "工作类型": "标注",
                    "出勤工时": 0,
                    "产出量": None,
                    "质检通过量": 35.1,
                },
            },
            # 3. External 大地 with positive hours and blank work_type
            {
                "record_id": "rec_ext_3",
                "fields": {
                    "项目编号": _formula_text("ZJT20260101001"),
                    "项目名称": "混合主项目",
                    "日期": _ms(2026, 5, 12),
                    "姓名": _rich_text("大地李四"),
                    "人员类型": "大地",
                    "工作类型": None,
                    "出勤工时": 6,
                    "产出量": 25,
                    "质检通过量": None,
                },
            },
            # 4. External blank 人员类型 -> skipped_rows
            {
                "record_id": "rec_ext_blank_type",
                "fields": {
                    "项目编号": _formula_text("ZJT20260101001"),
                    "项目名称": "混合主项目",
                    "日期": _ms(2026, 5, 12),
                    "姓名": _rich_text("无类型人员"),
                    "人员类型": None,
                    "工作类型": "培训",
                    "出勤工时": 0,
                    "产出量": 0,
                },
            },
            # 5. External blank 姓名 -> skipped_rows
            {
                "record_id": "rec_ext_blank_name",
                "fields": {
                    "项目编号": _formula_text("ZJT20260101001"),
                    "项目名称": "混合主项目",
                    "日期": _ms(2026, 5, 12),
                    "姓名": None,
                    "人员类型": "兼职",
                    "出勤工时": None,
                },
            },
            # 6. External unmatched project -> unmatched_project_rows
            {
                "record_id": "rec_ext_unmatched_proj",
                "fields": {
                    "项目编号": _formula_text("ZJ20260713567"),
                    "项目名称": "数字人Caption-运营",
                    "日期": _ms(2026, 5, 12),
                    "姓名": _rich_text("外部王五"),
                    "人员类型": "旌渝",
                    "工作类型": "标注",
                    "产出量": 10,
                },
            },
        ],
    }


def test_blank_internal_and_external_quantities_default_to_zero_after_mapping(output_env):
    snapshot = _sample_snapshot()
    internal = snapshot["internal_records"][0]["fields"]
    internal["产出量（实际）"] = " "
    internal.pop("有效产出量")
    external = snapshot["external_records"][2]["fields"]
    external["产出量"] = None
    facts = {fact.source_record_key: fact for fact in build_historical_output_plan(snapshot).facts}
    for key in ("internal:rec_int_1", "external:rec_ext_3"):
        fact = facts[key]
        assert fact.output_quantity == fact.effective_quantity == Decimal(0)
        assert fact.normalized_fields["产出量"] == fact.normalized_fields["有效产出量"] == "0"
    assert facts["internal:rec_int_1"].raw_fields == internal
    assert facts["external:rec_ext_3"].raw_fields == external
    assert not facts["external:rec_ext_3"].qc_backfilled_output


def test_dry_run_and_apply_historical_outputs_end_to_end(output_env, tmp_path, client):
    admin = output_env["admin"]
    mixed = output_env["mixed_project"]
    child = output_env["child_project"]
    trial = output_env["trial_project"]
    protected = output_env["protected_project"]

    snapshot_file = tmp_path / "snapshot.json"
    snapshot_file.write_text(json.dumps(_sample_snapshot(), ensure_ascii=False), encoding="utf-8")
    report_dir = tmp_path / "reports"

    # 1. Dry-run writes reports and makes ZERO DB writes.
    call_command(
        "import_feishu_historical_outputs",
        snapshot_file=str(snapshot_file),
        report_dir=str(report_dir),
    )
    assert ProjectOutputFact.objects.count() == 0
    assert ExternalWorkSubject.objects.count() == 0
    assert ProjectOutputConfiguration.objects.count() == 1  # only pre-existing protected config

    summary = json.loads((report_dir / "preview_summary.json").read_text(encoding="utf-8"))
    assert summary["planned_facts"]["internal"] == 5
    assert summary["planned_facts"]["external"] == 3
    assert summary["planned_facts"]["external_qc_backfilled_output"] == 1
    assert summary["projects"]["union"] == 2
    assert summary["projects"]["protected_existing_live_config"] == 1
    assert summary["unmatched_project_rows"]["total"] == 2
    assert summary["skipped_rows"]["total"] == 5
    assert summary["trial_non_trial_rows_retained"] == {"internal": 1}

    with (report_dir / "unmatched_project_rows.csv").open("r", encoding="utf-8-sig") as fh:
        unmatched_csv = list(csv.DictReader(fh))
    assert len(unmatched_csv) == 2

    with (report_dir / "skipped_rows.csv").open("r", encoding="utf-8-sig") as fh:
        skipped_csv = list(csv.DictReader(fh))
    assert len(skipped_csv) == 5

    # 2. Apply via management command.
    call_command(
        "import_feishu_historical_outputs",
        snapshot_file=str(snapshot_file),
        report_dir=str(report_dir),
        apply=True,
        actor_user_id=admin.pk,
        idempotency_key="hist-out-test-v1",
    )

    assert ProjectOutputFact.objects.count() == 8
    assert ProjectOutputSyncJob.objects.count() == 2
    job = ProjectOutputSyncJob.objects.get(project=mixed)
    assert job.diagnostics["evidence_status"] == "CAPTURED"
    client.force_login(admin)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=admin).pk
    session["iam_auth_version"] = admin.auth_version
    session.save()
    url = f"/api/v1/annotation-projects/output-jobs/{job.pk}"
    response = client.get(url)
    assert response.status_code == 200
    diagnostics = response.json()["diagnostics"]
    assert diagnostics["source_row_count"] == diagnostics["accepted_row_count"] > 0
    legacy = job.diagnostics.copy()
    legacy["capture_state"] = legacy.pop("evidence_status")
    ProjectOutputSyncJob.objects.filter(pk=job.pk).update(diagnostics=legacy)
    response = client.get(url)
    assert response.status_code == 200
    assert response.json()["diagnostics"] == diagnostics
    job.refresh_from_db()
    assert job.diagnostics == legacy
    assert (
        ProjectOutputConfiguration.objects.filter(
            logical_source_id=HISTORICAL_LOGICAL_SOURCE_ID
        ).count()
        == 2
    )
    assert ProjectMember.objects.count() == 0  # Plan A: no auto ACTIVE ProjectMember

    # Protected live config must remain completely untouched.
    live_cfg = ProjectOutputConfiguration.objects.get(project=protected)
    assert live_cfg.logical_source_id == "live-source-existing"
    assert live_cfg.validated_at is not None

    # Verify Plan A external QC-passed backfill preserves raw_fields['产出量'] = None.
    ext_backfilled = ProjectOutputFact.objects.get(
        project=mixed, source_record_key="external:rec_ext_2"
    )
    assert ext_backfilled.raw_fields["产出量"] is None
    assert ext_backfilled.output_quantity == Decimal("35.1")
    assert ext_backfilled.effective_quantity == Decimal("35.1")
    assert ext_backfilled.normalized_fields["产出量"] == "35.1"
    assert ext_backfilled.normalized_fields["有效产出量"] == "35.1"
    assert "质检通过量" not in ext_backfilled.normalized_fields
    assert "外部人员类型" not in ext_backfilled.normalized_fields
    assert ext_backfilled.person_type == "兼职"
    assert ext_backfilled.person_type_snapshot["source_kind"] == "external"
    assert ext_backfilled.person_type_snapshot["billing_key"] == "兼职"
    assert ext_backfilled.external_subject_id is not None
    assert ext_backfilled.external_identity_id is not None

    # Two rows for same external person on same project share ONE ExternalWorkSubject!
    ext_1 = ProjectOutputFact.objects.get(project=mixed, source_record_key="external:rec_ext_1")
    assert ext_1.output_quantity == Decimal("60")
    assert ext_1.effective_quantity == Decimal("55")
    assert ext_1.external_subject_id == ext_backfilled.external_subject_id
    assert ext_1.external_identity_id == ext_backfilled.external_identity_id
    assert ExternalWorkSubject.objects.count() == 2  # 外包张三 + 大地李四
    assert ExternalSourceIdentity.objects.count() == 2

    # Verify internal subproject matching vs free-text subtask & float quantization.
    int_1 = ProjectOutputFact.objects.get(project=mixed, source_record_key="internal:rec_int_1")
    assert int_1.subproject_identifier == str(child.pk)
    assert int_1.accuracy == Decimal("0.958333")
    assert int_1.work_type == "项目助理"

    int_2 = ProjectOutputFact.objects.get(project=mixed, source_record_key="internal:rec_int_2")
    assert int_2.subproject_identifier == ""
    assert "子任务名称" not in int_2.normalized_fields
    assert int_2.attendance_hours == Decimal("0")
    assert int_2.work_type == ""

    # 3. Verify live ERP read consumers (metrics, records, drilldown, external_people, costs).
    metrics = services.project_metrics(admin, mixed.pk)
    out = metrics["output"]
    assert out["source_status"] == "CONFIGURED"
    assert out["last_sync_status"] == "SUCCEEDED"
    assert out["can_sync"] is False  # historical-only config hides broken manual sync button
    assert out["data_issue_count"] == 0
    assert out["unknown_type_rows"] == 0
    # Internal outputs: 120 + 40 + 50 = 210; External outputs: 60 + 35.1 + 25 = 120.1; Total = 330.1
    assert Decimal(out["metrics"]["internal_output"]["value"]) == Decimal("210")
    assert Decimal(out["metrics"]["external_output"]["value"]) == Decimal("120.1")
    assert Decimal(out["metrics"]["total_output"]["value"]) == Decimal("330.1")
    assert Decimal(out["metrics"]["internal_hours"]["value"]) == Decimal("8")
    assert Decimal(out["metrics"]["external_hours"]["value"]) == Decimal("6")

    # Output records & person drilldown work for both internal and external people.
    rec_page = services.output_records(
        admin, mixed.pk, {"logical_source_id": HISTORICAL_LOGICAL_SOURCE_ID, "limit": 100}
    )
    assert rec_page["count"] == 6
    assert all(item["can_view_person"] for item in rec_page["items"])

    ext_person_recs = services.output_person_records(
        admin,
        mixed.pk,
        ext_1.person_key,
        {"logical_source_id": HISTORICAL_LOGICAL_SOURCE_ID, "limit": 20},
    )
    assert ext_person_recs["count"] == 2

    # External people library lists both subjects with proper date ranges.
    ext_list = services.external_people(admin, project_id=mixed.pk, limit=20)
    assert ext_list["count"] == 2
    by_name = {item["display_name"]: item for item in ext_list["items"]}
    assert by_name["外包张三"]["first_work_date"] == date(2026, 5, 10)
    assert by_name["外包张三"]["last_work_date"] == date(2026, 5, 11)
    assert by_name["外包张三"]["identity_status"] == "UNVERIFIED"

    # Cost/profit readiness also disables can_sync for historical-only config.
    cost_data = services.project_cost_profit(admin, mixed.pk)
    assert cost_data["output_readiness"]["source_status"] == "CONFIGURED"
    assert cost_data["output_readiness"]["can_sync"] is False

    # 4. TRIAL project hides non-试标 rows while TRIAL, exposes them once OPERATING.
    trial_metrics = services.project_metrics(admin, trial.pk)
    assert trial_metrics["output"]["detail_count"] == 1
    assert Decimal(trial_metrics["output"]["metrics"]["total_output"]["value"]) == Decimal("30")
    assert ProjectOutputParticipation.objects.filter(project=trial).count() == 1

    trial.status = "OPERATING"
    trial.save(update_fields=["status"])
    trial_metrics_after = services.project_metrics(admin, trial.pk)
    assert trial_metrics_after["output"]["detail_count"] == 2
    assert Decimal(trial_metrics_after["output"]["metrics"]["total_output"]["value"]) == Decimal(
        "110"
    )

    # 5. Scheduled sync MUST NOT queue jobs for historical-only (validated_at=None) configs!
    # Temporarily disable protected_project's live config to isolate historical configs.
    live_cfg.source_status = "DISABLED"
    live_cfg.save(update_fields=["source_status"])
    assert services.schedule_output_sync(slot="DAILY") == 0
    live_cfg.source_status = "CONFIGURED"
    live_cfg.save(update_fields=["source_status"])

    # 6. Idempotent replay with same idempotency_key -> replayed=True, no extra rows.
    plan = build_historical_output_plan(_sample_snapshot())
    replay = apply_historical_output_plan(plan, actor=admin, idempotency_key="hist-out-test-v1")
    assert replay["replayed"] is True
    assert ProjectOutputFact.objects.count() == 8
    assert ExternalWorkSubject.objects.count() == 2

    # Re-running with a NEW idempotency_key updates in place without creating duplicates.
    rerun = apply_historical_output_plan(plan, actor=admin, idempotency_key="hist-out-test-v2")
    assert rerun["replayed"] is False
    assert rerun["result"]["created_facts"] == 0
    assert rerun["result"]["updated_facts"] == 8
    assert rerun["result"]["created_external_subjects"] == 0
    assert ProjectOutputFact.objects.count() == 8
    assert ExternalWorkSubject.objects.count() == 2
    assert HistoricalProjectImportBatch.objects.count() == 2
    assert (
        BusinessOperation.objects.filter(action="historical_output_import.confirmed").count() == 2
    )


def _work_type_record(kind, record_id, work_type, **changes):
    fields = _sample_snapshot()[f"{kind}_records"][0]["fields"]
    return {"record_id": record_id, "fields": {**fields, "工作类型": work_type, **changes}}


def test_historical_work_type_renames_keep_source_fields_across_batches(output_env):
    snapshot = {
        "internal_records": [_work_type_record("internal", "i", _rich_text("助理"))],
        "external_records": [_work_type_record("external", "e", _formula_text("经理"))],
    }
    actor = output_env["admin"]
    plan = build_historical_output_plan(snapshot)
    assert [row.work_type for row in plan.facts] == ["项目助理", "项目经理"]
    apply_historical_output_plan(plan, actor=actor, idempotency_key="initial")
    # A partial reimport into a database with old participation tags.
    ProjectOutputParticipation.objects.filter(person__isnull=False).update(
        work_types=["助理", "标注"]
    )
    ProjectOutputParticipation.objects.filter(external_subject__isnull=False).update(
        work_types=["经理"]
    )
    result = apply_historical_output_plan(
        build_historical_output_plan(snapshot), actor=actor, idempotency_key="again"
    )["result"]
    assert result["created_facts"] == 0 and result["updated_facts"] == 2
    for kind, expected in (("internal", "项目助理"), ("external", "项目经理")):
        fact = ProjectOutputFact.objects.get(source_record_key__startswith=f"{kind}:")
        assert fact.work_type == fact.normalized_fields["工作类型"] == expected
        assert fact.raw_fields == snapshot[f"{kind}_records"][0]["fields"]
        participation = ProjectOutputParticipation.objects.get(
            person_id=fact.person_id, external_subject_id=fact.external_subject_id
        )
        assert set(participation.work_types) == (
            {"标注", "项目助理"} if kind == "internal" else {"项目经理"}
        )


@pytest.mark.parametrize("kind", ["internal", "external"])
def test_historical_rename_checks_content_and_skips_the_whole_group(output_env, kind, tmp_path):
    alias = _work_type_record(kind, "a", "经理", 出勤工时=8)
    full = _work_type_record(kind, "b", "项目经理", 出勤工时="8.0")
    other = _work_type_record(kind, "c", "助理")
    plan = build_historical_output_plan({f"{kind}_records": [alias, full, other]})
    assert [row.work_type for row in plan.facts] == ["项目助理"]
    assert {row["record_id"] for row in plan.work_type_conflicts} == {"a", "b"}
    assert plan.summary()["skipped_rows"]["total"] == 2
    if kind == "internal":
        assert plan.summary()["identities"]["internal_match_breakdown"] == {"ok_emp_no": 1}
    write_historical_output_reports(plan, tmp_path)
    with (tmp_path / "work_type_conflicts.csv").open(encoding="utf-8-sig") as f:
        assert {row["record_id"] for row in csv.DictReader(f)} == {"a", "b"}
    apply_historical_output_plan(plan, actor=output_env["admin"], idempotency_key="conflict")
    assert ProjectOutputFact.objects.get().source_record_key == f"{kind}:c"

    # Same identity and date with genuinely different quantities remains valid.
    full["fields"]["产出量（实际）" if kind == "internal" else "产出量"] = 200
    split = build_historical_output_plan({f"{kind}_records": [alias, full]})
    assert [row.work_type for row in split.facts] == ["项目经理", "项目经理"]
    assert not split.work_type_conflicts


def test_historical_rename_rechecks_conflicts_at_write_and_partial_reimport(output_env):
    actor = output_env["admin"]
    alias = _work_type_record("internal", "a", "经理")
    full = _work_type_record("internal", "b", "项目经理")
    other = _work_type_record("internal", "c", "助理")
    stale = build_historical_output_plan({"internal_records": [alias, other]})
    initial = build_historical_output_plan({"internal_records": [full]})
    apply_historical_output_plan(initial, actor=actor, idempotency_key="concurrent")
    saved = ProjectOutputFact.objects.get()
    result = apply_historical_output_plan(stale, actor=actor, idempotency_key="stale")["result"]
    assert result["created_facts"] == 1
    assert {row["record_id"] for row in result["work_type_conflicts"]} == {"a", "b"}
    assert not ProjectOutputFact.objects.filter(source_record_key="internal:a").exists()

    # Simulate an unresolved pre-upgrade pair. Importing just one side must not overwrite it.
    old = ProjectOutputFact.objects.get(pk=saved.pk)
    old.pk = None
    old.source_record_key = "internal:a"
    old.work_type = "经理"
    old.raw_fields["工作类型"] = old.normalized_fields["工作类型"] = "经理"
    old.save()
    for index, records in enumerate(([alias], [full], [alias, full])):
        plan = build_historical_output_plan({"internal_records": records})
        assert not plan.facts
        assert {row["record_id"] for row in plan.work_type_conflicts} == {"a", "b"}
        result = apply_historical_output_plan(plan, actor=actor, idempotency_key=f"replay-{index}")[
            "result"
        ]
        assert result["created_facts"] == result["updated_facts"] == 0
    assert ProjectOutputFact.objects.count() == 3
    assert ProjectOutputFact.objects.get(pk=old.pk).work_type == "经理"
    assert ProjectOutputFact.objects.get(pk=saved.pk).last_job_id == saved.last_job_id


@pytest.mark.parametrize("kind", ["internal", "external"])
@pytest.mark.parametrize("stale_preview", [False, True])
def test_rejected_moves_keep_their_previous_dates_occupied(output_env, kind, stale_preview):
    actor = output_env["admin"]

    def plan(*rows):
        records = [
            _work_type_record(kind, key, "经理", 出勤工时=8, 日期=_ms(2026, 5, day))
            for key, day in rows
        ]
        return build_historical_output_plan({f"{kind}_records": records})

    def apply(batch, key):
        return apply_historical_output_plan(batch, actor=actor, idempotency_key=key)["result"]

    apply(plan(("a", 10), ("b", 11)), "initial")
    if not stale_preview:
        apply(plan(("c", 12)), "occupied")
    # C blocks B, leaving B in A's way and A in D's way. E remains independent.
    batch = plan(("d", 10), ("a", 11), ("b", 12), ("e", 13))
    if stale_preview:
        assert len(batch.facts) == 4
        apply(plan(("c", 12)), "occupied")
    else:
        assert [row.source_record_key for row in batch.facts] == [f"{kind}:e"]
    result = apply(batch, "move")
    assert result["created_facts"] == 1 and result["updated_facts"] == 0
    assert {r["record_id"] for r in batch.skipped_rows} == {"d", "a", "b"}
    assert {r["record_id"] for r in result["work_type_conflicts"]} == {"a", "b", "c", "d"}
    assert list(
        ProjectOutputFact.objects.order_by("work_date").values_list(
            "source_record_key", "work_date", "attendance_hours"
        )
    ) == [
        (f"{kind}:{key}", date(2026, 5, day), 8)
        for key, day in (("a", 10), ("b", 11), ("c", 12), ("e", 13))
    ]


def test_historical_conflicts_do_not_affect_unrelated_types_or_trial_counts(output_env):
    project = output_env["trial_project"]
    records = [
        _work_type_record("internal", key, work, 项目编号=project.project_code)
        for key, work in (
            ("a", "经理"),
            ("b", "项目经理"),
            ("c", "标注"),
            ("d", "标注"),
            ("e", "高级项目助理"),
        )
    ]
    plan = build_historical_output_plan({"internal_records": records})
    assert [row.work_type for row in plan.facts] == ["标注", "标注", "高级项目助理"]
    assert plan.summary()["trial_non_trial_rows_retained"] == {"internal": 3}
