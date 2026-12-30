"""MMOS 2.0 人员成本等级动态变更与配置中心 Wave 1 端到端验收测试（AC01–AC18）。"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.utils import timezone

from granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from modules.annotation.models import (
    Customer,
    OperatingWeeklyReport,
    PositionCostRecalculation,
    Project,
    ProjectMember,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputSyncJob,
    ProjectRoleAssignment,
)
from modules.annotation.services import recalculate_operating_report
from modules.audit.models import BusinessOperation
from modules.hr.models import EmploymentAssignment, Person, PersonMonthlyCostLabel
from modules.hr.services import (
    current_monthly_cost_labels,
    import_monthly_cost_label,
    monthly_cost_labels,
)
from modules.hr.use_cases.assignment_write import replace_assignment
from modules.iam.finance_field_catalog import FINANCE_FIELDS, FINANCE_WORKSPACE
from modules.iam.models import FeishuIdentity
from modules.organization.models import CompanyCalendarDay, Organization, Position, WorkLocation
from modules.payroll import services as payroll_services
from modules.payroll.models import (
    CostGradeDeliveryScopeItem,
    CostGradeDeliveryScopeVersion,
    CostGradePositionMapping,
    CostGradeReevaluationBatch,
    CostGradeStandard,
    MonthlyCostLabelRate,
    PayrollCostGradeLog,
    PayrollEntity,
    PayrollProfileVersion,
    PayrollSpecialCostPlan,
)
from modules.payroll.use_cases.cost_grade_baseline import (
    BASELINE_PERSONAS_2026_12,
    BASELINE_STANDARDS_2026_12,
)

pytestmark = pytest.mark.django_db


def _sign_in(user) -> Client:
    client = Client()
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    return client


def _grant_position_cost_fields(person, *, edit: bool = False):
    catalog = FINANCE_FIELDS["position_cost"]
    for key in ("position_name", "effective_month", "daily_cost", "hourly_cost"):
        grant_operation(person, catalog[key].code())
    if edit:
        for key in ("effective_month", "daily_cost"):
            grant_operation(person, catalog[key].code("edit"))


def _make_finance_actor(settings, suffix: str):
    actor, person = create_ready_actor(settings, suffix=f"fin-{suffix}")
    attach_company_fixture(person)
    activate_granular_permissions()
    grant_operation(person, FINANCE_WORKSPACE)
    _grant_position_cost_fields(person, edit=True)
    for code in (
        "payroll.view_position_costs",
        "payroll.maintain_cost_grade_rates",
        "payroll.retry_position_cost_recalculation",
        "payroll.view_cost_grade_standards",
        "payroll.manage_cost_grade_standards",
        "payroll.view_cost_grade_mappings",
        "payroll.publish_cost_grade_reevaluation",
        "payroll.view_salary_profiles",
        "payroll.manage_salary_profiles",
        "payroll.manage_special_cost_plans",
        "hr.view_people",
        "hr.maintain_monthly_cost_label",
        "annotation.view_project",
        "annotation.view_operating_reports",
        "annotation.view_operating_finance",
        "annotation.view_operating_cost",
        "annotation.view_project_cost_details",
    ):
        grant_operation(person, code, scope="all")
    return actor, person, _sign_in(actor)


def _make_hr_comp_actor(settings, suffix: str, *, can_publish: bool = False):
    """人事运营与薪酬角色：严禁授予 iam.access_finance / 调价 / 财务重试权限。"""
    actor, person = create_ready_actor(settings, suffix=f"hrc-{suffix}")
    attach_company_fixture(person)
    activate_granular_permissions()
    for code in (
        "payroll.view_cost_grade_standards",
        "payroll.manage_cost_grade_standards",
        "payroll.view_cost_grade_mappings",
        "payroll.view_salary_profiles",
        "payroll.manage_salary_profiles",
        "payroll.manage_special_cost_plans",
        "hr.view_people",
        "hr.maintain_monthly_cost_label",
    ):
        grant_operation(person, code, scope="all")
    if can_publish:
        grant_operation(person, "payroll.publish_cost_grade_reevaluation", scope="all")
    return actor, person, _sign_in(actor)


def _make_pmo_actor(settings, suffix: str):
    """PMO 角色：只读映射 + F08 人工兜底，无薪资明文、无配置修改、无财务重试。"""
    actor, person = create_ready_actor(settings, suffix=f"pmo-{suffix}")
    attach_company_fixture(person)
    activate_granular_permissions()
    for code in (
        "payroll.view_cost_grade_mappings",
        "hr.view_people",
        "hr.maintain_monthly_cost_label",
    ):
        grant_operation(person, code, scope="all")
    return actor, person, _sign_in(actor)


def _make_ordinary_hr_actor(settings, suffix: str):
    """普通人事角色：仅 hr.view_people，无薪资与成本配置权限。"""
    actor, person = create_ready_actor(settings, suffix=f"ohr-{suffix}")
    attach_company_fixture(person)
    activate_granular_permissions()
    grant_operation(person, "hr.view_people", scope="all")
    return actor, person, _sign_in(actor)


def _setup_org_and_mappings(suffix: str = "s1"):
    company = Organization.objects.filter(organization_type="COMPANY").order_by("pk").first()
    if company is None:
        company = Organization.objects.create(
            organization_code=f"CO_CG_{suffix}",
            organization_name=f"沐晨科技-{suffix}",
            organization_type="COMPANY",
        )
    pe, _ = PayrollEntity.objects.get_or_create(
        code=f"PE_CG_{suffix}",
        defaults={"name": f"{company.organization_name}-{suffix}", "is_enabled": True},
    )
    delivery_root = Organization.objects.create(
        organization_code=f"DEPT_DEL_{suffix}",
        organization_name="AI数据交付中心",
        organization_type="DEPARTMENT",
        parent=company,
    )
    delivery_sub = Organization.objects.create(
        organization_code=f"DEPT_DEL_SUB_{suffix}",
        organization_name="交付一部",
        organization_type="DEPARTMENT",
        parent=delivery_root,
    )
    func_root = Organization.objects.create(
        organization_code=f"DEPT_FUNC_{suffix}",
        organization_name="职能中心",
        organization_type="DEPARTMENT",
        parent=company,
    )
    pmo_dept = Organization.objects.create(
        organization_code=f"DEPT_PMO_{suffix}",
        organization_name="PMO部",
        organization_type="DEPARTMENT",
        parent=func_root,
    )

    def mk_pos(code: str, name: str, dept: Organization) -> Position:
        return Position.objects.create(
            position_code=f"{code}_{suffix}",
            position_name=name,
            organization=company,
            department=dept,
        )

    positions = {
        "specialist": mk_pos("POS_SPEC", "标注专员", delivery_sub),
        "qc_eng": mk_pos("POS_QC_ENG", "质检工程师", delivery_sub),
        "qa_lead": mk_pos("POS_QA_LEAD", "质检组长（QA）", delivery_sub),
        "pa": mk_pos("POS_PA", "项目助理", delivery_sub),
        "pm": mk_pos("POS_PM", "项目经理", delivery_sub),
        "intern": mk_pos("POS_INTERN", "实习生", delivery_sub),
        "intern_online": mk_pos("POS_INTERN_ON", "线上实习生", delivery_sub),
        "intern_offline": mk_pos("POS_INTERN_OFF", "线下实习生", delivery_sub),
        "pmo_spec": mk_pos("POS_PMO", "PMO专员", pmo_dept),
        "fin_spec": mk_pos("POS_FIN", "财务专员", func_root),
    }

    CostGradeDeliveryScopeVersion.objects.all().delete()
    CostGradePositionMapping.objects.all().delete()
    scope_ver = CostGradeDeliveryScopeVersion.objects.create(month=date(2026, 12, 1), version=1)
    CostGradeDeliveryScopeItem.objects.create(
        scope_version=scope_ver, organization=delivery_root, include_descendants=True
    )
    mapping_specs = [
        (positions["specialist"], "PROFESSIONAL_BAND", "", "ANY"),
        (positions["qc_eng"], "PROFESSIONAL_BAND", "", "ANY"),
        (positions["qa_lead"], "FIXED_MANAGEMENT", "QA", "ANY"),
        (positions["pa"], "FIXED_MANAGEMENT", "PA", "ANY"),
        (positions["pm"], "FIXED_MANAGEMENT", "PM", "ANY"),
        (positions["intern"], "DELIVERY_INTERN", "", "ANY"),
        (positions["intern_online"], "DELIVERY_INTERN", "", "ONLINE"),
        (positions["intern_offline"], "DELIVERY_INTERN", "", "OFFLINE"),
    ]
    for pos, path_type, target_label, loc_mode in mapping_specs:
        CostGradePositionMapping.objects.create(
            month=date(2026, 12, 1),
            position=pos,
            path_type=path_type,
            target_label=target_label,
            location_mode=loc_mode,
            is_active=True,
            version=1,
        )

    creator = get_user_model().objects.order_by("pk").first()
    loc_online = WorkLocation.objects.create(
        code=f"LOC_ON_{suffix}",
        creation_key=uuid4(),
        name="线上远程",
        status=WorkLocation.Status.IN_USE,
        validity_mode=WorkLocation.Mode.ALWAYS_ENABLED,
        created_by=creator,
    )
    loc_offline = WorkLocation.objects.create(
        code=f"LOC_OFF_{suffix}",
        creation_key=uuid4(),
        name="重庆-汉国中心",
        status=WorkLocation.Status.IN_USE,
        validity_mode=WorkLocation.Mode.ALWAYS_ENABLED,
        created_by=creator,
    )

    return {
        "company": company,
        "payroll_entity": pe,
        "delivery_root": delivery_root,
        "delivery_sub": delivery_sub,
        "func_root": func_root,
        "pmo_dept": pmo_dept,
        "positions": positions,
        "loc_online": loc_online,
        "loc_offline": loc_offline,
    }


def _mk_profile(actor, org: dict, **kwargs):
    return payroll_services.create_payroll_profile(
        actor, payroll_entity_id=org["payroll_entity"].pk, **kwargs
    )


def _project_cost_total(viewer_client: Client, project_id: int) -> Decimal | None:
    resp = viewer_client.get(f"/api/v1/annotation-projects/projects/{project_id}/cost-profit")
    assert resp.status_code == 200, resp.content
    val = resp.json()["totals"]["cost"]["value"]
    return Decimal(val) if val is not None else None


def _create_employee(
    org: dict,
    emp_no: str,
    name: str,
    *,
    dept: Organization,
    position: Position,
    effective_from: date = date(2026, 12, 1),
    employment_type: str = "FULL_TIME",
    work_location: WorkLocation | None = None,
) -> tuple[Person, EmploymentAssignment]:
    person = Person.objects.create(
        employee_no=emp_no,
        name=name,
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status=Person.EmploymentStatus.EMPLOYED,
        employment_type=employment_type,
        company=org["company"],
        organization=dept,
        position=position,
        work_location_ref=work_location,
        work_location=work_location.name if work_location else "",
    )
    assignment = EmploymentAssignment.objects.create(
        person=person,
        company=org["company"],
        organization=dept,
        position=position,
        employment_type=employment_type,
        is_primary=True,
        status="ACTIVE",
        effective_from=effective_from,
        company_name_snapshot=org["company"].organization_name,
        department_name_snapshot=dept.organization_name,
        position_name_snapshot=position.position_name,
        work_location=work_location,
        work_location_name_snapshot=work_location.name if work_location else None,
    )
    return person, assignment


def _make_weekly_report(
    viewer,
    company: Organization,
    worker: Person,
    *,
    code: str,
    work_date: date,
    hours: int = 8,
) -> tuple[Project, OperatingWeeklyReport]:
    # 业务周必须以周五起始（数据库约束 operating_week_starts_friday）
    week_start = work_date - timedelta(days=(work_date.weekday() - 4) % 7)
    customer, _ = Customer.objects.get_or_create(
        customer_code="CUST_CG_W1", defaults={"customer_name": "成本中心测试客户"}
    )
    project = Project.objects.create(
        project_code=code,
        project_name=code,
        pm=worker,
        customer=customer,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        status="WAITING_TRIAL",
        started_on=week_start,
        ended_on=week_start + timedelta(days=6),
    )
    config = ProjectOutputConfiguration.objects.create(
        project=project,
        logical_source_id=code,
        source_status="CONFIGURED",
        updated_by=viewer,
    )
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=viewer,
        date_from=week_start,
        date_to=project.ended_on,
        source_version=config.version,
        logical_source_id=code,
        status="SUCCEEDED",
    )
    ProjectOutputFact.objects.create(
        project=project,
        source_version=config.version,
        logical_source_id=code,
        source_record_key=f"{code}-1",
        business_key=f"{code}-1",
        last_job=job,
        person_key=worker.employee_no,
        person=worker,
        employee_no=worker.employee_no,
        person_name=worker.name,
        person_type="INTERNAL",
        work_date=work_date,
        work_type="标注",
        attendance_hours=hours,
        settlement_hours=hours,
    )
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        CompanyCalendarDay.objects.get_or_create(
            company=company,
            day=day,
            defaults={"is_working_day": True, "updated_by": viewer},
        )
    report = OperatingWeeklyReport.objects.create(
        project=project,
        week_start=week_start,
        first_submitted_at=timezone.now(),
        checked_quantity="8",
        subsidy="0",
        extra_cost="0",
        created_by=viewer,
        idempotency_key=code,
        request_digest=code,
    )
    assert recalculate_operating_report(report.pk, report.desired_version) in {
        "SUCCEEDED",
        "CURRENT",
    }
    report.refresh_from_db()
    return project, report


# ===========================================================================
# AC01: 16 项基准迁移、人员画像完整存储、标准与单价拆分不截断沿用、权限解耦
# ===========================================================================


def test_ac01_seed_baseline_inheritance_decoupled_hrc_and_metadata_update(settings):
    _, _, fin_client = _make_finance_actor(settings, "ac01")
    hrc_user, _, hrc_client = _make_hr_comp_actor(settings, "ac01")

    # 1. 验证 2026-12 种子数据完整：16 项基准 + L0-L8 原文 9 段画像含换行符
    seeded = {r.label: r for r in CostGradeStandard.objects.filter(month=date(2026, 12, 1))}
    assert len(seeded) == 16
    for label, display_name, lower, upper, _med, _unit, _rate, _pos in BASELINE_STANDARDS_2026_12:
        row = seeded[label]
        assert row.display_name == display_name
        assert row.salary_lower == lower
        assert row.salary_upper == upper
    for label, expected_persona in BASELINE_PERSONAS_2026_12.items():
        assert seeded[label].persona == expected_persona
        assert "\n" in seeded[label].persona

    # 2. 财务与无 iam.access_finance 的人事运营与薪酬均可查询 2027-01 沿用基准
    fin_resp = fin_client.get("/api/v1/payroll/cost-grade-center/standards", {"month": "2027-01"})
    hrc_resp = hrc_client.get("/api/v1/payroll/cost-grade-center/standards", {"month": "2027-01"})
    assert fin_resp.status_code == 200
    assert hrc_resp.status_code == 200
    assert fin_resp.json()["can_edit_rates"] is True
    assert fin_resp.json()["can_edit_standards"] is True
    assert hrc_resp.json()["can_edit_rates"] is False
    assert hrc_resp.json()["can_edit_standards"] is True
    assert len(hrc_resp.json()["items"]) == 16

    l1_item = next(i for i in hrc_resp.json()["items"] if i["label"] == "L1")
    assert l1_item["standard_effective_month"] == "2026-12"
    assert l1_item["rate_effective_month"] == "2026-12"
    assert l1_item["daily_rate"] == "407.15"

    # 3. 人事运营与薪酬保存 500+ 字多行画像，不截断、不触碰 MonthlyCostLabelRate，写入审计
    long_persona = "第一段：核心交付能力评估说明。\n" + ("持续高质量完成标注与质检任务，" * 40)
    assert len(long_persona) > 500
    before_rate_count = MonthlyCostLabelRate.objects.filter(
        month=date(2027, 1, 1), label="L1"
    ).count()
    upd = hrc_client.put(
        "/api/v1/payroll/cost-grade-center/standards/L1",
        {
            "month": "2027-01",
            "display_name": "L1-更新展示名",
            "median_value": "5500.00",
            "median_unit": "MONTHLY",
            "positioning": "高级一线交付基石",
            "persona": long_persona,
            "expected_version": l1_item["standard_version"],
        },
        content_type="application/json",
    )
    assert upd.status_code == 200
    updated_l1 = next(i for i in upd.json()["items"] if i["label"] == "L1")
    assert updated_l1["persona"] == long_persona
    assert updated_l1["standard_effective_month"] == "2027-01"
    # 单价表 100% 未被触碰，单价仍沿用 2026-12
    assert updated_l1["rate_effective_month"] == "2026-12"
    assert (
        MonthlyCostLabelRate.objects.filter(month=date(2027, 1, 1), label="L1").count()
        == before_rate_count
    )
    assert BusinessOperation.objects.filter(
        actor=hrc_user, action="payroll.cost_grade_standard_updated"
    ).exists()

    # 4. 乐观锁冲突返回 409
    stale = hrc_client.put(
        "/api/v1/payroll/cost-grade-center/standards/L1",
        {
            "month": "2027-01",
            "display_name": "L1-旧版本",
            "positioning": "旧版本",
            "persona": "旧内容",
            "expected_version": l1_item["standard_version"],
        },
        content_type="application/json",
    )
    assert stale.status_code == 409


# ===========================================================================
# AC02: 仅财务可调价、时薪自动计算、单价沿用与下月截止重算
# ===========================================================================


def test_ac02_finance_only_rate_edit_and_project_cost_boundaries(settings, monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: datetime(2027, 4, 1, tzinfo=UTC))
    fin_user, _, fin_client = _make_finance_actor(settings, "ac02")
    _, _, hrc_client = _make_hr_comp_actor(settings, "ac02")
    org = _setup_org_and_mappings("ac02")

    # 准备 L3 员工（2026-12 起生效）
    worker, _ = _create_employee(
        org, "CG-AC02-1", "陈三", dept=org["delivery_sub"], position=org["positions"]["specialist"]
    )
    import_monthly_cost_label(
        person_id=worker.pk,
        month=date(2026, 12, 1),
        label="L3",
        delivery_line="交付一部",
        source_record_id="ac02-dec",
    )

    # 1. 人事运营与薪酬调用调价接口返回 403
    mar_std = fin_client.get("/api/v1/payroll/cost-grade-rates", {"month": "2027-03"}).json()
    l3_mar = next(r for r in mar_std["items"] if r["label"] == "L3")
    denied = hrc_client.put(
        "/api/v1/payroll/cost-grade-rates/L3",
        {"month": "2027-03", "daily_rate": "620.00", "expected_version": l3_mar["version"]},
        content_type="application/json",
    )
    assert denied.status_code == 403

    # 2. 财务先设置 2027-03 L3 = 620.00，再设置 2027-01 L3 = 600.00
    r_mar = fin_client.put(
        "/api/v1/payroll/cost-grade-rates/L3",
        {"month": "2027-03", "daily_rate": "620.00", "expected_version": l3_mar["version"]},
        content_type="application/json",
    )
    assert r_mar.status_code == 200

    jan_rates = fin_client.get("/api/v1/payroll/cost-grade-rates", {"month": "2027-01"}).json()
    l3_jan = next(r for r in jan_rates["items"] if r["label"] == "L3")
    r_jan = fin_client.put(
        "/api/v1/payroll/cost-grade-rates/L3",
        {"month": "2027-01", "daily_rate": "600.00", "expected_version": l3_jan["version"]},
        content_type="application/json",
    )
    assert r_jan.status_code == 200
    l3_after = next(r for r in r_jan.json()["items"] if r["label"] == "L3")
    assert Decimal(l3_after["hourly_rate"]) == Decimal("75.0000")

    # 3. 核验 4 个月 4 小时项目成本：2026-12=258.75, 2027-01=300.00, 2027-02=300.00, 2027-03=310.00
    expected = [
        ("AC02-DEC", date(2026, 12, 10), Decimal("258.75")),
        ("AC02-JAN", date(2027, 1, 10), Decimal("300.00")),
        ("AC02-FEB", date(2027, 2, 10), Decimal("300.00")),
        ("AC02-MAR", date(2027, 3, 10), Decimal("310.00")),
    ]
    for code, work_day, expected_cost in expected:
        proj, _ = _make_weekly_report(
            fin_user, org["company"], worker, code=code, work_date=work_day, hours=4
        )
        assert _project_cost_total(fin_client, proj.pk) == expected_cost


# ===========================================================================
# AC03: 薪资区间连续性校验（断档 / 重叠 422，首尾相接放行）
# ===========================================================================


def test_ac03_band_continuity_validation(settings):
    _, _, hrc_client = _make_hr_comp_actor(settings, "ac03")
    _setup_org_and_mappings("ac03")

    # 1. 断档：L0 上限=5000，将 L1 下限改为 5100 -> 422
    gap_resp = hrc_client.post(
        "/api/v1/payroll/cost-grade-center/reevaluations/preview",
        {
            "target_month": "2027-02",
            "mode": "RULE_CHANGE",
            "draft_standards": [{"label": "L1", "salary_lower": 5100}],
        },
        content_type="application/json",
    )
    assert gap_resp.status_code == 422
    assert "L1 薪资下限必须等于 L0 薪资上限 + 1" in gap_resp.json()["detail"]

    # 2. 重叠：L1 下限改为 4900 -> 422
    overlap_resp = hrc_client.post(
        "/api/v1/payroll/cost-grade-center/reevaluations/preview",
        {
            "target_month": "2027-02",
            "mode": "RULE_CHANGE",
            "draft_standards": [{"label": "L1", "salary_lower": 4900}],
        },
        content_type="application/json",
    )
    assert overlap_resp.status_code == 422
    assert "L1 薪资下限必须等于 L0 薪资上限 + 1" in overlap_resp.json()["detail"]

    # 3. 同步改 L0 上限=5100 且 L1 下限=5101 -> 200
    ok_resp = hrc_client.post(
        "/api/v1/payroll/cost-grade-center/reevaluations/preview",
        {
            "target_month": "2027-02",
            "mode": "RULE_CHANGE",
            "draft_standards": [
                {"label": "L0", "salary_upper": 5100},
                {"label": "L1", "salary_lower": 5101},
            ],
        },
        content_type="application/json",
    )
    assert ok_resp.status_code == 200


# ===========================================================================
# AC04: F02 精确映射消除模糊误判 + PMO 只读 / 写 403
# ===========================================================================


def test_ac04_exact_mappings_no_fuzzy_match_and_pmo_readonly(settings):
    fin_user, _, fin_client = _make_finance_actor(settings, "ac04")
    _, _, pmo_client = _make_pmo_actor(settings, "ac04")
    org = _setup_org_and_mappings("ac04")

    # 1. PMO 只读映射返回 200 且 can_edit=False；校验与试算返回 403
    pmo_get = pmo_client.get("/api/v1/payroll/cost-grade-center/mappings", {"month": "2027-01"})
    assert pmo_get.status_code == 200
    assert pmo_get.json()["can_edit"] is False
    assert len(pmo_get.json()["mappings"]) == 8

    pmo_val = pmo_client.post(
        "/api/v1/payroll/cost-grade-center/mappings/validate",
        {"month": "2027-01", "mappings": []},
        content_type="application/json",
    )
    assert pmo_val.status_code == 403
    pmo_prev = pmo_client.post(
        "/api/v1/payroll/cost-grade-center/reevaluations/preview",
        {"target_month": "2027-01", "mode": "RULE_CHANGE"},
        content_type="application/json",
    )
    assert pmo_prev.status_code == 403

    # 2. 职能岗位 PMO专员 不允许配进交付映射（422）；同一岗位重复映射被拦截（422）
    bad_func = fin_client.post(
        "/api/v1/payroll/cost-grade-center/mappings/validate",
        {
            "month": "2027-01",
            "mappings": [
                {
                    "position_id": org["positions"]["pmo_spec"].pk,
                    "path_type": "FIXED_MANAGEMENT",
                    "target_label": "PM",
                    "location_mode": "ANY",
                    "is_active": True,
                }
            ],
        },
        content_type="application/json",
    )
    assert bad_func.status_code == 422

    dup_pos = fin_client.post(
        "/api/v1/payroll/cost-grade-center/mappings/validate",
        {
            "month": "2027-01",
            "mappings": [
                {
                    "position_id": org["positions"]["qc_eng"].pk,
                    "path_type": "PROFESSIONAL_BAND",
                    "target_label": "",
                    "location_mode": "ANY",
                    "is_active": True,
                },
                {
                    "position_id": org["positions"]["qc_eng"].pk,
                    "path_type": "FIXED_MANAGEMENT",
                    "target_label": "QA",
                    "location_mode": "ANY",
                    "is_active": True,
                },
            ],
        },
        content_type="application/json",
    )
    assert dup_pos.status_code == 422

    # 3. 实测 3 位员工：PMO专员(无标签/非待补), 质检工程师(L2 非 QA), 质检组长（QA）(QA=406.44)
    p_pmo, _ = _create_employee(
        org,
        "CG-AC04-PMO",
        "职员PMO",
        dept=org["pmo_dept"],
        position=org["positions"]["pmo_spec"],
        effective_from=date(2027, 1, 1),
    )
    p_qc, _ = _create_employee(
        org,
        "CG-AC04-QC",
        "质检员小王",
        dept=org["delivery_sub"],
        position=org["positions"]["qc_eng"],
        effective_from=date(2027, 1, 1),
    )
    p_qa, _ = _create_employee(
        org,
        "CG-AC04-QA",
        "质检组长老李",
        dept=org["delivery_sub"],
        position=org["positions"]["qa_lead"],
        effective_from=date(2027, 1, 1),
    )

    _mk_profile(
        fin_user,
        org,
        person_id=p_pmo.pk,
        effective_from=date(2027, 1, 1),
        p_amount=Decimal("7500.00"),
    )
    _mk_profile(
        fin_user,
        org,
        person_id=p_qc.pk,
        effective_from=date(2027, 1, 1),
        p_amount=Decimal("6500.00"),
    )
    _mk_profile(
        fin_user,
        org,
        person_id=p_qa.pk,
        effective_from=date(2027, 1, 1),
        p_amount=Decimal("8000.00"),
    )

    labels = monthly_cost_labels([p_pmo.pk, p_qc.pk, p_qa.pk], date(2027, 1, 1))
    assert p_pmo.pk not in labels
    assert labels[p_qc.pk]["label"] == "L2"
    assert labels[p_qa.pk]["label"] == "QA"
    assert payroll_services.monthly_cost_rates(date(2027, 1, 1))["QA"] == Decimal("406.44")

    pending_resp = pmo_client.get(
        "/api/v1/hr/people", {"cost_label_pending": "true", "cost_month": "2027-01-01"}
    )
    assert pending_resp.status_code == 200
    pending_ids = {item["person_id"] for item in pending_resp.json()["items"]}
    assert p_pmo.pk not in pending_ids


# ===========================================================================
# AC05: 试用期按 100%（P+A+M）定级，转正后等级平稳不变
# ===========================================================================


def test_ac05_probation_uses_full_pam_not_probation_ratio(settings):
    fin_user, _, _ = _make_finance_actor(settings, "ac05")
    org = _setup_org_and_mappings("ac05")

    person, _ = _create_employee(
        org,
        "CG-AC05-1",
        "试用小赵",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2027, 1, 5),
    )
    detail = _mk_profile(
        fin_user,
        org,
        person_id=person.pk,
        effective_from=date(2027, 1, 5),
        is_probation=True,
        probation_ratio=Decimal("0.8000"),
        p_amount=Decimal("5500.00"),
    )
    # 100% P=5500 -> L1（绝非 5500*0.8=4400 -> L0）
    assert monthly_cost_labels([person.pk], date(2027, 1, 1))[person.pk]["label"] == "L1"

    payroll_services.create_payroll_profile_version(
        fin_user,
        person.pk,
        effective_from=date(2027, 4, 5),
        change_type=PayrollProfileVersion.ChangeType.CONVERSION,
        expected_version=detail["version"],
        is_probation=False,
        p_amount=Decimal("5500.00"),
        reason="按期转正",
    )
    assert monthly_cost_labels([person.pk], date(2027, 5, 1))[person.pk]["label"] == "L1"


# ===========================================================================
# AC06: 专员岗 M≠0 按 P+A+M 计入并上浮复核台账 + 严格权限与脱敏
# ===========================================================================


def test_ac06_specialist_m_nonzero_review_permissions_and_timeline_masking(settings):
    fin_user, _, fin_client = _make_finance_actor(settings, "ac06")
    _, _, hrc_client = _make_hr_comp_actor(settings, "ac06")
    _, _, pmo_client = _make_pmo_actor(settings, "ac06")
    _, _, ohr_client = _make_ordinary_hr_actor(settings, "ac06")
    org = _setup_org_and_mappings("ac06")

    p1, _ = _create_employee(
        org,
        "CG-AC06-1",
        "专员甲",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2027, 1, 1),
    )
    p2, a2 = _create_employee(
        org,
        "CG-AC06-2",
        "专员乙",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2027, 1, 1),
    )
    d1 = _mk_profile(
        fin_user,
        org,
        person_id=p1.pk,
        effective_from=date(2027, 1, 1),
        p_amount=Decimal("4800.00"),
        m_amount=Decimal("500.00"),
    )
    _mk_profile(
        fin_user,
        org,
        person_id=p2.pk,
        effective_from=date(2027, 1, 1),
        p_amount=Decimal("4800.00"),
        m_amount=Decimal("500.00"),
    )
    assert monthly_cost_labels([p1.pk], date(2027, 1, 1))[p1.pk]["label"] == "L1"
    assert PayrollProfileVersion.objects.get(profile__person=p1).specialist_m_nonzero is True

    # 财务和人事运营与薪酬可查复核台账
    for cli in (fin_client, hrc_client):
        rev = cli.get("/api/v1/payroll/cost-grade-center/reviews/specialist-m-nonzero")
        assert rev.status_code == 200
        ids = {row["person_id"] for row in rev.json()["items"]}
        assert {p1.pk, p2.pk}.issubset(ids)

    # PMO 与普通人事查复核台账一律 403
    assert (
        pmo_client.get("/api/v1/payroll/cost-grade-center/reviews/specialist-m-nonzero").status_code
        == 403
    )
    assert (
        ohr_client.get("/api/v1/payroll/cost-grade-center/reviews/specialist-m-nonzero").status_code
        == 403
    )

    # 普通人事与 PMO 查时间轴返回 200，但不含 P/A/M 薪资明文
    for cli in (pmo_client, ohr_client):
        tl = cli.get(f"/api/v1/payroll/cost-grade-center/people/{p1.pk}/timeline")
        assert tl.status_code == 200
        body = tl.content.decode("utf-8")
        assert "4800" not in body
        assert "5300" not in body
        assert tl.json()["items"][0]["after_label"] == "L1"
        assert tl.json()["items"][0]["source_mode"] == "AUTO_STANDARD"

    # p1 修正 M=0，p2 调岗为 PA，两人均自动退出复核台账
    payroll_services.create_payroll_profile_version(
        fin_user,
        p1.pk,
        effective_from=date(2027, 2, 1),
        change_type=PayrollProfileVersion.ChangeType.MANUAL_ADJUSTMENT,
        expected_version=d1["version"],
        p_amount=Decimal("5300.00"),
        m_amount=Decimal("0.00"),
        reason="修正管理津贴归零",
    )
    replace_assignment(
        actor=fin_user,
        person=p2,
        current=a2,
        company=org["company"],
        department=org["delivery_sub"],
        position=org["positions"]["pa"],
        manager=None,
        date=date(2027, 2, 1),
        reason="晋升项目助理",
    )
    rev_after = fin_client.get("/api/v1/payroll/cost-grade-center/reviews/specialist-m-nonzero")
    assert rev_after.status_code == 200
    after_ids = {row["person_id"] for row in rev_after.json()["items"]}
    assert p1.pk not in after_ids
    assert p2.pk not in after_ids


# ===========================================================================
# AC07: 小数连续分段（左开右闭，5000.50 落入 L1 而非误判 L8）
# ===========================================================================


def test_ac07_continuous_decimal_band_boundaries(settings):
    fin_user, _, _ = _make_finance_actor(settings, "ac07")
    org = _setup_org_and_mappings("ac07")
    cases = [
        ("CG-AC07-1", Decimal("3200.00"), "L0"),
        ("CG-AC07-2", Decimal("5000.00"), "L0"),
        ("CG-AC07-3", Decimal("5000.50"), "L1"),
        ("CG-AC07-4", Decimal("35000.00"), "L8"),
    ]
    for emp_no, amount, expected_label in cases:
        person, _ = _create_employee(
            org,
            emp_no,
            emp_no,
            dept=org["delivery_sub"],
            position=org["positions"]["specialist"],
            effective_from=date(2027, 1, 1),
        )
        _mk_profile(
            fin_user, org, person_id=person.pk, effective_from=date(2027, 1, 1), p_amount=amount
        )
        got = monthly_cost_labels([person.pk], date(2027, 1, 1))[person.pk]["label"]
        assert got == expected_label, f"{amount} expected {expected_label}, got {got}"


# ===========================================================================
# AC08 & AC09: 4A 次月生效 vs 1A 当月立即生效 + 项目成本验证
# ===========================================================================


def test_ac08_and_ac09_4a_vs_1a_effective_month_and_project_costs(settings, monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: datetime(2027, 3, 1, tzinfo=UTC))
    fin_user, _, fin_client = _make_finance_actor(settings, "ac0809")
    org = _setup_org_and_mappings("ac0809")

    # AC08: 存量已有 L0，1月15日涨薪至 6500 -> 1月仍 L0(363.47)，2月变 L2(457.73)
    p_old, _ = _create_employee(
        org,
        "CG-AC08-1",
        "老员工",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2026, 12, 1),
    )
    d_old = _mk_profile(
        fin_user,
        org,
        person_id=p_old.pk,
        effective_from=date(2026, 12, 1),
        p_amount=Decimal("4500.00"),
    )
    assert monthly_cost_labels([p_old.pk], date(2027, 1, 1))[p_old.pk]["label"] == "L0"

    payroll_services.create_payroll_profile_version(
        fin_user,
        p_old.pk,
        effective_from=date(2027, 1, 15),
        change_type=PayrollProfileVersion.ChangeType.MANUAL_ADJUSTMENT,
        expected_version=d_old["version"],
        p_amount=Decimal("6500.00"),
        reason="绩效调薪",
    )
    assert monthly_cost_labels([p_old.pk], date(2027, 1, 1))[p_old.pk]["label"] == "L0"
    assert monthly_cost_labels([p_old.pk], date(2027, 2, 1))[p_old.pk]["label"] == "L2"

    # 档案的薪资标准已变，生效档位、日价、人员摘要和列表筛选仍按当月计价。
    with monkeypatch.context() as clock:
        clock.setattr(timezone, "now", lambda: datetime(2027, 1, 20, tzinfo=UTC))
        jan_grade = payroll_services.payroll_profile_detail(fin_user, p_old.pk)["cost_grade"]
        assert jan_grade["standard_label"] == "L2"
        assert jan_grade["effective_label"] == "L0"
        assert jan_grade["daily_rate"] == "363.47"
        summary = payroll_services.payroll_person_profile_summary(fin_user, p_old.pk)["summary"]
        assert summary["effective_cost_label"] == "L0"
        matches = payroll_services.list_payroll_profiles(
            fin_user, search=p_old.employee_no, cost_label="L0"
        )
        assert matches["total"] == 1
        assert matches["items"][0]["effective_cost_label"] == "L0"
        future = payroll_services.list_payroll_profiles(
            fin_user, search=p_old.employee_no, cost_label="L2"
        )
        assert future["total"] == 0
    feb_grade = payroll_services.payroll_profile_detail(fin_user, p_old.pk, as_of=date(2027, 2, 1))[
        "cost_grade"
    ]
    assert feb_grade["effective_label"] == "L2"
    assert feb_grade["daily_rate"] == "457.73"

    proj_jan, _ = _make_weekly_report(
        fin_user, org["company"], p_old, code="AC08-JAN", work_date=date(2027, 1, 20), hours=8
    )
    proj_feb, _ = _make_weekly_report(
        fin_user, org["company"], p_old, code="AC08-FEB", work_date=date(2027, 2, 5), hours=8
    )
    assert _project_cost_total(fin_client, proj_jan.pk) == Decimal("363.47")
    assert _project_cost_total(fin_client, proj_feb.pk) == Decimal("457.73")

    # AC09: 新入职 2027-02-15 无既有标签，P=5500 -> 1A 立即当月生效 2027-02=L1(407.15)
    p_new, _ = _create_employee(
        org,
        "CG-AC09-1",
        "新员工",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2027, 2, 15),
    )
    _mk_profile(
        fin_user,
        org,
        person_id=p_new.pk,
        effective_from=date(2027, 2, 15),
        p_amount=Decimal("5500.00"),
    )
    feb_label = monthly_cost_labels([p_new.pk], date(2027, 2, 1))[p_new.pk]
    assert feb_label["label"] == "L1"
    assert feb_label["pending"] is False
    proj_new, _ = _make_weekly_report(
        fin_user, org["company"], p_new, code="AC09-FEB", work_date=date(2027, 2, 18), hours=8
    )
    assert _project_cost_total(fin_client, proj_new.pk) == Decimal("407.15")

    # 二月重评仅覆盖月初在职人员，不能把月中入职的 L1 按月初缺薪资改成待补。
    url = "/api/v1/payroll/cost-grade-center/reevaluations"
    preview = fin_client.post(
        f"{url}/preview", {"target_month": "2027-02"}, content_type="application/json"
    )
    assert preview.status_code == 200
    batch = CostGradeReevaluationBatch.objects.get(pk=preview.json()["id"])
    assert batch.items.filter(person=p_old).exists()
    assert not batch.items.filter(person=p_new).exists()
    published = fin_client.post(
        f"{url}/{batch.pk}/publish",
        {
            "preview_digest": batch.preview_digest,
            "reason": "二月规则调整重评",
            "confirm_high_risk": True,
        },
        content_type="application/json",
    )
    assert published.status_code == 200
    assert monthly_cost_labels([p_new.pk], date(2027, 2, 1))[p_new.pk] == feb_label
    assert _project_cost_total(fin_client, proj_new.pk) == Decimal("407.15")


# ===========================================================================
# AC10 & AC11: F05 跨线调岗（职能->交付 1A+待补清单 / 交付->职能 4A+显式取消）
# ===========================================================================


def test_ac10_and_ac11_cross_line_transfers_pending_and_explicit_cancel(settings, monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: datetime(2027, 6, 1, tzinfo=UTC))
    fin_user, _, fin_client = _make_finance_actor(settings, "ac1011")
    org = _setup_org_and_mappings("ac1011")

    # AC10-A: 职能有薪资(7800)于 2027-03-12 调入交付 -> 1A 当月 2027-03=L3
    p_a, a_a = _create_employee(
        org,
        "CG-AC10-A",
        "转入有薪",
        dept=org["func_root"],
        position=org["positions"]["fin_spec"],
        effective_from=date(2027, 1, 1),
    )
    _mk_profile(
        fin_user,
        org,
        person_id=p_a.pk,
        effective_from=date(2027, 1, 1),
        p_amount=Decimal("7800.00"),
    )
    replace_assignment(
        actor=fin_user,
        person=p_a,
        current=a_a,
        company=org["company"],
        department=org["delivery_sub"],
        position=org["positions"]["specialist"],
        manager=None,
        date=date(2027, 3, 12),
        reason="跨线支援交付",
    )
    assert monthly_cost_labels([p_a.pk], date(2027, 3, 1))[p_a.pk]["label"] == "L3"

    # AC10-B: 职能无薪资于 2027-03-12 调入交付 -> PENDING，补录薪资后转 L1 并退出待补
    p_b, a_b = _create_employee(
        org,
        "CG-AC10-B",
        "转入无薪",
        dept=org["func_root"],
        position=org["positions"]["fin_spec"],
        effective_from=date(2027, 1, 1),
    )
    p_c, _ = _create_employee(
        org,
        "CG-AC10-C",
        "纯职能对照",
        dept=org["func_root"],
        position=org["positions"]["fin_spec"],
        effective_from=date(2027, 1, 1),
    )
    replace_assignment(
        actor=fin_user,
        person=p_b,
        current=a_b,
        company=org["company"],
        department=org["delivery_sub"],
        position=org["positions"]["specialist"],
        manager=None,
        date=date(2027, 3, 12),
        reason="转入交付待建薪资",
    )
    b_mar = monthly_cost_labels([p_b.pk], date(2027, 3, 1))[p_b.pk]
    assert b_mar["status"] == PersonMonthlyCostLabel.LabelStatus.PENDING
    assert b_mar["pending"] is True

    pend1 = fin_client.get(
        "/api/v1/hr/people", {"cost_label_pending": "true", "cost_month": "2027-03-01"}
    ).json()
    pend1_ids = {row["person_id"] for row in pend1["items"]}
    assert p_b.pk in pend1_ids
    assert p_c.pk not in pend1_ids

    _mk_profile(
        fin_user,
        org,
        person_id=p_b.pk,
        effective_from=date(2027, 3, 12),
        p_amount=Decimal("5200.00"),
    )
    assert monthly_cost_labels([p_b.pk], date(2027, 3, 1))[p_b.pk]["label"] == "L1"
    pend2 = fin_client.get(
        "/api/v1/hr/people", {"cost_label_pending": "true", "cost_month": "2027-03-01"}
    ).json()
    assert p_b.pk not in {row["person_id"] for row in pend2["items"]}

    # AC11: 交付 -> 职能（1日当月取消；10日次月显式 CANCELLED，不进入待补清单）
    p_d1, a_d1 = _create_employee(
        org,
        "CG-AC11-D1",
        "1日转职能",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2027, 1, 1),
    )
    p_d2, a_d2 = _create_employee(
        org,
        "CG-AC11-D2",
        "10日转职能",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2027, 1, 1),
    )
    _mk_profile(
        fin_user,
        org,
        person_id=p_d1.pk,
        effective_from=date(2027, 1, 1),
        p_amount=Decimal("6500.00"),
    )
    _mk_profile(
        fin_user,
        org,
        person_id=p_d2.pk,
        effective_from=date(2027, 1, 1),
        p_amount=Decimal("6500.00"),
    )

    replace_assignment(
        actor=fin_user,
        person=p_d1,
        current=a_d1,
        company=org["company"],
        department=org["func_root"],
        position=org["positions"]["fin_spec"],
        manager=None,
        date=date(2027, 4, 1),
        reason="月初转职能",
    )
    assert monthly_cost_labels([p_d1.pk], date(2027, 3, 1))[p_d1.pk]["label"] == "L2"
    d1_apr = monthly_cost_labels([p_d1.pk], date(2027, 4, 1))[p_d1.pk]
    assert d1_apr["label"] == ""
    assert d1_apr["status"] == PersonMonthlyCostLabel.LabelStatus.CANCELLED
    assert d1_apr["pending"] is False

    replace_assignment(
        actor=fin_user,
        person=p_d2,
        current=a_d2,
        company=org["company"],
        department=org["func_root"],
        position=org["positions"]["fin_spec"],
        manager=None,
        date=date(2027, 4, 10),
        reason="月中转职能",
    )
    assert monthly_cost_labels([p_d2.pk], date(2027, 4, 1))[p_d2.pk]["label"] == "L2"
    proj_apr, _ = _make_weekly_report(
        fin_user, org["company"], p_d2, code="AC11-APR", work_date=date(2027, 4, 6), hours=8
    )
    assert _project_cost_total(fin_client, proj_apr.pk) == Decimal("457.73")

    d2_may = monthly_cost_labels([p_d2.pk], date(2027, 5, 1))[p_d2.pk]
    assert d2_may["label"] == ""
    assert d2_may["status"] == PersonMonthlyCostLabel.LabelStatus.CANCELLED
    assert d2_may["pending"] is False
    for day, label in ((date(2027, 4, 20), "L2"), (date(2027, 5, 1), "")):
        grade = payroll_services.payroll_profile_detail(fin_user, p_d2.pk, as_of=day)["cost_grade"]
        assert grade["effective_label"] == label
    pend_may = fin_client.get(
        "/api/v1/hr/people", {"cost_label_pending": "true", "cost_month": "2027-05-01"}
    ).json()
    assert p_d2.pk not in {row["person_id"] for row in pend_may["items"]}


# ===========================================================================
# AC12: 交付内调岗/实习生切地点/地点冲突保护/历史补录防倒灌/同日合并与薪资冲突保护
# ===========================================================================


def test_ac12_delivery_internal_transfers_guards_and_conflicts(settings):
    fin_user, _, _ = _make_finance_actor(settings, "ac12")
    org = _setup_org_and_mappings("ac12")

    # 1. 专员于 2027-05-01 调岗为 PA（不改薪资）-> 2027-05=PA
    p1, a1 = _create_employee(
        org,
        "CG-AC12-1",
        "专员升PA",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2027, 1, 1),
    )
    _mk_profile(
        fin_user, org, person_id=p1.pk, effective_from=date(2027, 1, 1), p_amount=Decimal("5500.00")
    )
    assert monthly_cost_labels([p1.pk], date(2027, 4, 1))[p1.pk]["label"] == "L1"
    replace_assignment(
        actor=fin_user,
        person=p1,
        current=a1,
        company=org["company"],
        department=org["delivery_sub"],
        position=org["positions"]["pa"],
        manager=None,
        date=date(2027, 5, 1),
        reason="岗位晋升PA",
    )
    assert monthly_cost_labels([p1.pk], date(2027, 5, 1))[p1.pk]["label"] == "PA"

    # 2. 线上实习生于 2027-05-18 改线下实习生+重庆办公 -> 5月线上，6月线下
    p_int, a_int = _create_employee(
        org,
        "CG-AC12-INT",
        "实习生小钱",
        dept=org["delivery_sub"],
        position=org["positions"]["intern_online"],
        effective_from=date(2027, 5, 1),
        employment_type="INTERN",
        work_location=org["loc_online"],
    )
    _mk_profile(
        fin_user,
        org,
        person_id=p_int.pk,
        effective_from=date(2027, 5, 1),
        p_amount=Decimal("3000.00"),
    )
    assert monthly_cost_labels([p_int.pk], date(2027, 5, 1))[p_int.pk]["label"] == "线上实习生"

    p_int.work_location_ref = org["loc_offline"]
    p_int.work_location = org["loc_offline"].name
    p_int.save(update_fields=["work_location_ref", "work_location"])
    a_int2 = replace_assignment(
        actor=fin_user,
        person=p_int,
        current=a_int,
        company=org["company"],
        department=org["delivery_sub"],
        position=org["positions"]["intern_offline"],
        manager=None,
        date=date(2027, 5, 18),
        reason="转入重庆线下实习",
    )
    assert monthly_cost_labels([p_int.pk], date(2027, 5, 1))[p_int.pk]["label"] == "线上实习生"
    assert monthly_cost_labels([p_int.pk], date(2027, 6, 1))[p_int.pk]["label"] == "线下实习生"

    # 3. 地点冲突保护：线下实习生岗位配线上远程地点 -> 保留旧标签 + 记 LOCATION_CONFLICT
    p_int.work_location_ref = org["loc_online"]
    p_int.work_location = org["loc_online"].name
    p_int.save(update_fields=["work_location_ref", "work_location"])
    replace_assignment(
        actor=fin_user,
        person=p_int,
        current=a_int2,
        company=org["company"],
        department=org["delivery_sub"],
        position=org["positions"]["intern_offline"],
        manager=None,
        date=date(2027, 7, 1),
        reason="冲突测试",
    )
    assert monthly_cost_labels([p_int.pk], date(2027, 7, 1))[p_int.pk]["label"] == "线下实习生"
    assert PayrollCostGradeLog.objects.filter(
        person=p_int,
        source_mode=PayrollCostGradeLog.SourceMode.LOCATION_CONFLICT,
        location_conflict=True,
    ).exists()

    # 4. 历史补录任职（早于当前主任职）不覆写当前标签
    hist_assign = EmploymentAssignment.objects.create(
        person=p1,
        company=org["company"],
        organization=org["func_root"],
        position=org["positions"]["fin_spec"],
        is_primary=True,
        status="CLOSED",
        effective_from=date(2026, 6, 1),
        effective_to=date(2026, 12, 31),
    )
    res_hist = payroll_services.recalculate_cost_grade_for_assignment(
        person=p1,
        assignment=hist_assign,
        effective_date=date(2026, 6, 1),
        before_department_id=org["delivery_sub"].pk,
        actor=fin_user,
    )
    assert res_hist is None
    assert monthly_cost_labels([p1.pk], date(2027, 5, 1))[p1.pk]["label"] == "PA"

    # 5. 同日薪资冲突（CONFLICT_PENDING）阻断自动改标，确认排序后再同步
    p_conf, _ = _create_employee(
        org,
        "CG-AC12-CONF",
        "同日冲突员",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2027, 1, 1),
    )
    d_conf = _mk_profile(
        fin_user,
        org,
        person_id=p_conf.pk,
        effective_from=date(2027, 1, 1),
        p_amount=Decimal("4500.00"),
    )
    assert monthly_cost_labels([p_conf.pk], date(2027, 1, 1))[p_conf.pk]["label"] == "L0"
    d_conf2 = payroll_services.create_payroll_profile_version(
        fin_user,
        p_conf.pk,
        effective_from=date(2027, 2, 1),
        change_type=PayrollProfileVersion.ChangeType.MANUAL_ADJUSTMENT,
        expected_version=d_conf["version"],
        p_amount=Decimal("5500.00"),
        reason="第一次调薪",
    )
    assert monthly_cost_labels([p_conf.pk], date(2027, 2, 1))[p_conf.pk]["label"] == "L1"
    d_conf3 = payroll_services.create_payroll_profile_version(
        fin_user,
        p_conf.pk,
        effective_from=date(2027, 2, 1),
        change_type=PayrollProfileVersion.ChangeType.MANUAL_ADJUSTMENT,
        expected_version=d_conf2["version"],
        p_amount=Decimal("7800.00"),
        reason="同日第二次调薪冲突",
    )
    # 冲突待裁决期间仍保留 L1，不得抢写 L3
    assert monthly_cost_labels([p_conf.pk], date(2027, 2, 1))[p_conf.pk]["label"] == "L1"
    versions = sorted(
        PayrollProfileVersion.objects.filter(
            profile__person=p_conf, effective_from=date(2027, 2, 1)
        ).values_list("pk", flat=True)
    )
    payroll_services.resolve_same_day_conflict(
        fin_user,
        p_conf.pk,
        conflict_date=date(2027, 2, 1),
        ordered_version_ids=versions,
        expected_version=d_conf3["version"],
        reason="确认第二次调薪生效",
    )
    assert monthly_cost_labels([p_conf.pk], date(2027, 2, 1))[p_conf.pk]["label"] == "L3"


# ===========================================================================
# AC13: 特殊方案自定义日单价 + 期内变更刷新标准 + 每日 Celery 自动回退（实跑 actor=None 审计）
# ===========================================================================


def test_ac13_special_cost_plan_daily_rate_and_daily_expiry_sweep(settings, monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: datetime(2027, 2, 10, tzinfo=UTC))
    fin_user, _, fin_client = _make_finance_actor(settings, "ac13")
    org = _setup_org_and_mappings("ac13")

    s1, _ = _create_employee(
        org,
        "CG-AC13-1",
        "特训交付员",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2026, 12, 1),
    )
    s2, a2 = _create_employee(
        org,
        "CG-AC13-2",
        "特训转职能",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2026, 12, 1),
    )
    d1 = _mk_profile(
        fin_user,
        org,
        person_id=s1.pk,
        effective_from=date(2026, 12, 1),
        p_amount=Decimal("4500.00"),
    )
    _mk_profile(
        fin_user,
        org,
        person_id=s2.pk,
        effective_from=date(2026, 12, 1),
        p_amount=Decimal("4500.00"),
    )

    # 1. 非标准自定义标签缺少 daily_rate 返回 422
    no_rate = fin_client.post(
        f"/api/v1/payroll/profiles/{s1.pk}/special-cost-plans",
        {
            "plan_name": "魔鬼训练营",
            "label": "魔鬼训练营-M1",
            "effective_from": "2027-01-01",
            "effective_to": "2027-01-31",
            "note": "专项培训核算",
        },
        content_type="application/json",
    )
    assert no_rate.status_code == 422

    # 2. 携带 daily_rate=220.00 创建成功
    for target in (s1, s2):
        ok = fin_client.post(
            f"/api/v1/payroll/profiles/{target.pk}/special-cost-plans",
            {
                "plan_name": "魔鬼训练营",
                "label": "魔鬼训练营-M1",
                "daily_rate": "220.00",
                "effective_from": "2027-01-01",
                "effective_to": "2027-01-31",
                "note": "专项培训日单价核算",
            },
            content_type="application/json",
        )
        assert ok.status_code == 200
        assert ok.json()["daily_rate"] == "220.00"

    # 验证停用缺原因 -> 422
    plan1 = PayrollSpecialCostPlan.objects.get(person=s1)
    bad_deact = fin_client.post(
        f"/api/v1/payroll/profiles/{s1.pk}/special-cost-plans/{plan1.pk}/deactivate",
        {"reason": "   ", "expected_version": plan1.version},
        content_type="application/json",
    )
    assert bad_deact.status_code == 422

    # 3. 有效期内项目成本按自定义日单价 220.00 计算（8小时 = 220.00）
    proj_jan, _ = _make_weekly_report(
        fin_user, org["company"], s1, code="AC13-JAN", work_date=date(2027, 1, 12), hours=8
    )
    assert _project_cost_total(fin_client, proj_jan.pk) == Decimal("220.00")

    # 4. 期内 s1 涨薪至 5500(L1)，s2 调岗至职能；有效期内 2027-01 仍为特训标签
    payroll_services.create_payroll_profile_version(
        fin_user,
        s1.pk,
        effective_from=date(2027, 1, 15),
        change_type=PayrollProfileVersion.ChangeType.MANUAL_ADJUSTMENT,
        expected_version=d1["version"],
        p_amount=Decimal("5500.00"),
        reason="期内涨薪",
    )
    replace_assignment(
        actor=fin_user,
        person=s2,
        current=a2,
        company=org["company"],
        department=org["func_root"],
        position=org["positions"]["fin_spec"],
        manager=None,
        date=date(2027, 1, 20),
        reason="期内转职能",
    )
    assert monthly_cost_labels([s1.pk], date(2027, 1, 1))[s1.pk]["label"] == "魔鬼训练营-M1"
    assert monthly_cost_labels([s2.pk], date(2027, 1, 1))[s2.pk]["label"] == "魔鬼训练营-M1"
    assert monthly_cost_labels([s1.pk], date(2027, 2, 1))[s1.pk]["label"] == "L1"
    # 清除预同步的 2027-02 行，验证定时任务独立执行时 actor=None 写入与审计均不崩溃
    PersonMonthlyCostLabel.objects.filter(person=s1, month=date(2027, 2, 1)).delete()

    # 5. 真实执行每日定时任务 sweep_expired_special_cost_plans（不 mock record_business_operation）
    sweep_res = payroll_services.sweep_expired_special_cost_plans(as_of=date(2027, 2, 1))
    assert sweep_res["reverted"] == 1
    assert sweep_res["cancelled"] == 1

    assert monthly_cost_labels([s1.pk], date(2027, 2, 1))[s1.pk]["label"] == "L1"
    s2_feb = monthly_cost_labels([s2.pk], date(2027, 2, 1))[s2.pk]
    assert s2_feb["label"] == ""
    assert s2_feb["status"] == PersonMonthlyCostLabel.LabelStatus.CANCELLED

    # 验证系统任务 actor=None 审计成功落库
    assert BusinessOperation.objects.filter(
        actor=None,
        action="payroll_special_cost_plan.expired_reverted",
        object_type="payroll_special_cost_plan",
    ).exists()
    assert BusinessOperation.objects.filter(
        actor=None,
        action="person.monthly_cost_label_auto_updated",
        object_type="person_monthly_cost_label",
    ).exists()


# ===========================================================================
# AC14: F03 规则改版试算、高风险发布权限、指纹防漂移 409、并发锁 409、四项保护机制
# ===========================================================================


def test_ac14_rule_reevaluation_preview_digest_high_risk_and_protections(settings):
    fin_user, _, fin_client = _make_finance_actor(settings, "ac14")
    _, hrc_person, hrc_client = _make_hr_comp_actor(settings, "ac14", can_publish=False)
    org = _setup_org_and_mappings("ac14")

    # 1. 验证 IAM 授权目录中高风险标记 high_risk=True
    from modules.iam.permission_catalog import catalog_items

    pub_perm = next(
        item
        for item in catalog_items()
        if item["code"] == "payroll.publish_cost_grade_reevaluation"
    )
    assert pub_perm["high_risk"] is True

    # 2. 准备 5 人在 2027-02 均 P=5050（当前 L1）：3 人正常自动、1 人特殊方案、1 人人工覆盖
    people = []
    for idx in range(5):
        p, _ = _create_employee(
            org,
            f"CG-AC14-{idx}",
            f"重评员{idx}",
            dept=org["delivery_sub"],
            position=org["positions"]["specialist"],
            effective_from=date(2027, 1, 1),
        )
        _mk_profile(
            fin_user,
            org,
            person_id=p.pk,
            effective_from=date(2027, 1, 1),
            p_amount=Decimal("5050.00"),
        )
        people.append(p)

    # people[3] 挂特殊成本方案（2027-02 有效）
    payroll_services.create_special_cost_plan(
        fin_user,
        people[3].pk,
        plan_name="特训方案",
        label="特训-AC14",
        daily_rate=Decimal("260.00"),
        effective_from=date(2027, 2, 1),
        effective_to=date(2027, 2, 28),
        note="特训保护测试",
    )
    # people[4] 在 2027-02 有人工覆盖标签 L2
    p4_ver = monthly_cost_labels([people[4].pk], date(2027, 2, 1))[people[4].pk]["version"]
    man_resp = fin_client.put(
        f"/api/v1/hr/people/{people[4].pk}/monthly-cost-label",
        {
            "month": "2027-02-01",
            "label": "L2",
            "expected_version": p4_ver,
            "reason": "人工锁定业务特批档位",
        },
        content_type="application/json",
    )
    assert man_resp.status_code == 200

    # 3. 试算将 L0 上限调至 5100、L1 下限调至 5101（生效月 2027-02）
    prev = hrc_client.post(
        "/api/v1/payroll/cost-grade-center/reevaluations/preview",
        {
            "target_month": "2027-02",
            "mode": "RULE_CHANGE",
            "draft_standards": [
                {"label": "L0", "salary_upper": 5100},
                {"label": "L1", "salary_lower": 5101},
            ],
            "overwrite_manual": False,
        },
        content_type="application/json",
    )
    assert prev.status_code == 200
    p_data = prev.json()
    assert p_data["downgraded_count"] == 3
    assert p_data["special_preserved_count"] == 1

    # 4. 无 publish 权限者发布返回 403
    no_pub = hrc_client.post(
        f"/api/v1/payroll/cost-grade-center/reevaluations/{p_data['id']}/publish",
        {
            "preview_digest": p_data["preview_digest"],
            "reason": "年度标准区间调整",
            "confirm_high_risk": True,
        },
        content_type="application/json",
    )
    assert no_pub.status_code == 403

    # 5. 授予 publish 权限后，若并发修改了底层映射，旧 preview_digest 发布必须报 409 防漂移
    grant_operation(hrc_person, "payroll.publish_cost_grade_reevaluation", scope="all")
    mapping_row = CostGradePositionMapping.objects.filter(
        position=org["positions"]["specialist"]
    ).first()
    mapping_row.version += 1
    mapping_row.save(update_fields=["version"])
    drift = hrc_client.post(
        f"/api/v1/payroll/cost-grade-center/reevaluations/{p_data['id']}/publish",
        {
            "preview_digest": p_data["preview_digest"],
            "reason": "年度标准区间调整",
            "confirm_high_risk": True,
        },
        content_type="application/json",
    )
    assert drift.status_code == 409

    # 6. 并发 RUNNING 互斥测试 -> 409
    prev2 = hrc_client.post(
        "/api/v1/payroll/cost-grade-center/reevaluations/preview",
        {
            "target_month": "2027-02",
            "mode": "RULE_CHANGE",
            "draft_standards": [
                {"label": "L0", "salary_upper": 5100},
                {"label": "L1", "salary_lower": 5101},
            ],
            "overwrite_manual": False,
        },
        content_type="application/json",
    ).json()
    running_blocker = CostGradeReevaluationBatch.objects.create(
        target_month=date(2027, 2, 1),
        mode=CostGradeReevaluationBatch.Mode.RULE_CHANGE,
        status=CostGradeReevaluationBatch.Status.RUNNING,
        preview_digest="x" * 64,
    )
    busy = hrc_client.post(
        f"/api/v1/payroll/cost-grade-center/reevaluations/{prev2['id']}/publish",
        {
            "preview_digest": prev2["preview_digest"],
            "reason": "并发发布互斥验证",
            "confirm_high_risk": True,
        },
        content_type="application/json",
    )
    assert busy.status_code == 409
    running_blocker.delete()

    for confirmation in ({}, {"confirm_high_risk": False}):
        unconfirmed = hrc_client.post(
            f"/api/v1/payroll/cost-grade-center/reevaluations/{prev2['id']}/publish",
            {
                "preview_digest": prev2["preview_digest"],
                "reason": "未勾选高风险确认",
                **confirmation,
            },
            content_type="application/json",
        )
        assert unconfirmed.status_code == 422
    assert CostGradeReevaluationBatch.objects.get(pk=prev2["id"]).status == "PREVIEW"

    # 7. 正常发布 -> COMPLETED：前 3 人 2027-02=L0（2027-01 不变），特训与人工均受保护
    pub = hrc_client.post(
        f"/api/v1/payroll/cost-grade-center/reevaluations/{prev2['id']}/publish",
        {
            "preview_digest": prev2["preview_digest"],
            "reason": "正式发布年度标准调整",
            "confirm_high_risk": True,
        },
        content_type="application/json",
    )
    assert pub.status_code == 200
    assert pub.json()["status"] == "COMPLETED"

    for p in people[:3]:
        assert monthly_cost_labels([p.pk], date(2027, 1, 1))[p.pk]["label"] == "L1"
        assert monthly_cost_labels([p.pk], date(2027, 2, 1))[p.pk]["label"] == "L0"
    assert (
        monthly_cost_labels([people[3].pk], date(2027, 2, 1))[people[3].pk]["label"] == "特训-AC14"
    )
    assert monthly_cost_labels([people[4].pk], date(2027, 2, 1))[people[4].pk]["label"] == "L2"

    # 8. overwrite_manual=True 显式覆盖人工标签
    prev3 = fin_client.post(
        "/api/v1/payroll/cost-grade-center/reevaluations/preview",
        {
            "target_month": "2027-02",
            "mode": "RULE_CHANGE",
            "overwrite_manual": True,
        },
        content_type="application/json",
    ).json()
    pub3 = fin_client.post(
        f"/api/v1/payroll/cost-grade-center/reevaluations/{prev3['id']}/publish",
        {
            "preview_digest": prev3["preview_digest"],
            "reason": "显式勾选覆盖人工标签",
            "confirm_high_risk": True,
        },
        content_type="application/json",
    )
    assert pub3.status_code == 200
    assert monthly_cost_labels([people[4].pk], date(2027, 2, 1))[people[4].pk]["label"] == "L0"


# ===========================================================================
# AC15: 2027-01 切换校准清洗历史脏标签，2026-12 历史标签与项目成本纹丝不动
# ===========================================================================


def test_ac15_cutover_calibration_preserves_2026_12_and_cleans_2027_01(settings, monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: datetime(2027, 1, 20, tzinfo=UTC))
    fin_user, _, fin_client = _make_finance_actor(settings, "ac15")
    org = _setup_org_and_mappings("ac15")

    p_pmo, _ = _create_employee(
        org,
        "CG-AC15-PMO",
        "历史误标PMO",
        dept=org["pmo_dept"],
        position=org["positions"]["pmo_spec"],
        effective_from=date(2026, 12, 1),
    )
    p_qc, _ = _create_employee(
        org,
        "CG-AC15-QC",
        "历史误标质检",
        dept=org["delivery_sub"],
        position=org["positions"]["qc_eng"],
        effective_from=date(2026, 12, 1),
    )
    # 建薪资档案（PMO 7500, 质检 6500），并人为写入 2026-12 历史脏标签 PM / QA
    _mk_profile(
        fin_user,
        org,
        person_id=p_pmo.pk,
        effective_from=date(2026, 12, 1),
        p_amount=Decimal("7500.00"),
    )
    _mk_profile(
        fin_user,
        org,
        person_id=p_qc.pk,
        effective_from=date(2026, 12, 1),
        p_amount=Decimal("6500.00"),
    )
    PersonMonthlyCostLabel.objects.update_or_create(
        person=p_pmo,
        month=date(2026, 12, 1),
        defaults={"source_label": "PM", "manual_label": "", "label_status": "AUTO_STANDARD"},
    )
    PersonMonthlyCostLabel.objects.update_or_create(
        person=p_qc,
        month=date(2026, 12, 1),
        defaults={"source_label": "QA", "manual_label": "", "label_status": "AUTO_STANDARD"},
    )
    november = payroll_services.payroll_profile_detail(fin_user, p_qc.pk, as_of=date(2026, 11, 30))[
        "cost_grade"
    ]
    assert november["effective_label"] == november["standard_label"]
    assert november["effective_label"] != "QA"
    dec_proj, _ = _make_weekly_report(
        fin_user, org["company"], p_qc, code="AC15-DEC", work_date=date(2026, 12, 10), hours=8
    )
    dec_cost_before = _project_cost_total(fin_client, dec_proj.pk)
    assert dec_cost_before == Decimal("406.44")  # QA 2026-12 单价

    prev = fin_client.post(
        "/api/v1/payroll/cost-grade-center/reevaluations/preview",
        {"target_month": "2027-01", "mode": "CUTOVER_CALIBRATION"},
        content_type="application/json",
    )
    assert prev.status_code == 200
    p_data = prev.json()
    pub = fin_client.post(
        f"/api/v1/payroll/cost-grade-center/reevaluations/{p_data['id']}/publish",
        {
            "preview_digest": p_data["preview_digest"],
            "reason": "2027-01切换期校准清理",
            "confirm_high_risk": True,
        },
        content_type="application/json",
    )
    assert pub.status_code == 200

    # 2027-01 已清洗为 PMO=CANCELLED、质检工程师=L2
    pmo_jan = monthly_cost_labels([p_pmo.pk], date(2027, 1, 1))[p_pmo.pk]
    assert pmo_jan["label"] == ""
    assert pmo_jan["status"] == PersonMonthlyCostLabel.LabelStatus.CANCELLED
    assert monthly_cost_labels([p_qc.pk], date(2027, 1, 1))[p_qc.pk]["label"] == "L2"

    # 2026-12 历史标签与项目成本 100% 保持不动
    assert monthly_cost_labels([p_pmo.pk], date(2026, 12, 1))[p_pmo.pk]["label"] == "PM"
    assert monthly_cost_labels([p_qc.pk], date(2026, 12, 1))[p_qc.pk]["label"] == "QA"
    assert _project_cost_total(fin_client, dec_proj.pk) == dec_cost_before


# ===========================================================================
# AC16: F08 人工兜底必填原因、非交付二次确认 409、次月自动定级不被永久锁死
# ===========================================================================


def test_ac16_manual_override_reason_functional_confirm_and_next_month_auto(
    settings, django_assert_max_num_queries
):
    fin_user, _, _ = _make_finance_actor(settings, "ac16")
    _, _, pmo_client = _make_pmo_actor(settings, "ac16")
    _, _, ohr_client = _make_ordinary_hr_actor(settings, "ac16")
    org = _setup_org_and_mappings("ac16")

    p_del, _ = _create_employee(
        org,
        "CG-AC16-DEL",
        "兜底交付员",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2027, 1, 1),
    )
    p_func, _ = _create_employee(
        org,
        "CG-AC16-FUNC",
        "职能特批员",
        dept=org["func_root"],
        position=org["positions"]["fin_spec"],
        effective_from=date(2027, 1, 1),
    )
    d_del = _mk_profile(
        fin_user,
        org,
        person_id=p_del.pk,
        effective_from=date(2027, 1, 1),
        p_amount=Decimal("4500.00"),
    )

    del_ver = monthly_cost_labels([p_del.pk], date(2027, 1, 1))[p_del.pk]["version"]

    # 1. 无权角色（普通人事 / PM）返回 403
    denied = ohr_client.put(
        f"/api/v1/hr/people/{p_del.pk}/monthly-cost-label",
        {
            "month": "2027-01-01",
            "label": "L1",
            "expected_version": del_ver,
            "reason": "尝试越权修改成本标签",
        },
        content_type="application/json",
    )
    assert denied.status_code == 403

    # 2. 原因不足 5 字返回 422
    short_reason = pmo_client.put(
        f"/api/v1/hr/people/{p_del.pk}/monthly-cost-label",
        {"month": "2027-01-01", "label": "L1", "expected_version": del_ver, "reason": "太短"},
        content_type="application/json",
    )
    assert short_reason.status_code == 422

    # 3. 职能人员手填未传 confirm_functional_override=True 返回 409；传入 True 后 200 并写审计
    # 人员列表批量读取只查一次范围（版本、根部门、子树）、人员、任职和月度标签。
    with django_assert_max_num_queries(6):
        labels = current_monthly_cost_labels([p_func.pk, p_del.pk], month=date(2027, 1, 1))
    for employee, requires_confirmation in ((p_func, True), (p_del, False)):
        assert labels[employee.pk]["requires_functional_confirmation"] is requires_confirmation
        lookup = pmo_client.get(
            f"/api/v1/hr/people/{employee.pk}/monthly-cost-label", {"month": "2027-01-01"}
        )
        assert lookup.status_code == 200
        assert lookup.json()["requires_functional_confirmation"] is requires_confirmation
    need_confirm = pmo_client.put(
        f"/api/v1/hr/people/{p_func.pk}/monthly-cost-label",
        {
            "month": "2027-01-01",
            "label": "L2",
            "expected_version": 0,
            "reason": "职能临时支援交付项目核算",
        },
        content_type="application/json",
    )
    assert need_confirm.status_code == 409
    ok_func = pmo_client.put(
        f"/api/v1/hr/people/{p_func.pk}/monthly-cost-label",
        {
            "month": "2027-01-01",
            "label": "L2",
            "expected_version": 0,
            "reason": "职能临时支援交付项目核算",
            "confirm_functional_override": True,
        },
        content_type="application/json",
    )
    assert ok_func.status_code == 200
    assert ok_func.json()["requires_functional_confirmation"] is True
    assert BusinessOperation.objects.filter(
        action="person.monthly_cost_label_corrected",
        object_type="person_monthly_cost_label",
        after__functional_override=True,
    ).exists()

    # 4. PMO 手填 2027-01=L1；随后 2027-02-01 调薪至 7500 -> 2027-02=L3，2027-01 保持 L1
    ok_del = pmo_client.put(
        f"/api/v1/hr/people/{p_del.pk}/monthly-cost-label",
        {
            "month": "2027-01-01",
            "label": "L1",
            "expected_version": del_ver,
            "reason": "一月专项人工核定L1档位",
        },
        content_type="application/json",
    )
    assert ok_del.status_code == 200
    corrected = payroll_services.payroll_profile_detail(
        fin_user, p_del.pk, as_of=date(2027, 1, 20)
    )["cost_grade"]
    assert corrected["standard_label"] == "L0"
    assert corrected["effective_label"] == "L1"
    assert corrected["source_mode"] == "MANUAL_OVERRIDE"
    assert corrected["daily_rate"] == "407.15"
    assert monthly_cost_labels([p_del.pk], date(2027, 1, 1))[p_del.pk]["label"] == "L1"

    payroll_services.create_payroll_profile_version(
        fin_user,
        p_del.pk,
        effective_from=date(2027, 2, 1),
        change_type=PayrollProfileVersion.ChangeType.MANUAL_ADJUSTMENT,
        expected_version=d_del["version"],
        p_amount=Decimal("7500.00"),
        reason="二月正式晋级调薪",
    )
    assert monthly_cost_labels([p_del.pk], date(2027, 1, 1))[p_del.pk]["label"] == "L1"
    assert monthly_cost_labels([p_del.pk], date(2027, 2, 1))[p_del.pk]["label"] == "L3"


# ===========================================================================
# AC17: 项目人员 V2.5 展示标准/特批日单价与零薪资明文 + 跨项目 PM 403/404 隔离
# ===========================================================================


def test_ac17_project_personnel_cost_visibility_and_isolation(settings, monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: datetime(2027, 1, 15, tzinfo=UTC))
    fin_user, _, _ = _make_finance_actor(settings, "ac17")
    org = _setup_org_and_mappings("ac17")

    pm_user, pm_person = create_ready_actor(settings, suffix="ac17-pm")
    pa_user, pa_person = create_ready_actor(settings, suffix="ac17-pa")
    qa_user, qa_person = create_ready_actor(settings, suffix="ac17-qa")
    other_pm_user, other_pm_person = create_ready_actor(settings, suffix="ac17-extpm")
    for p in (pm_person, pa_person, qa_person, other_pm_person):
        attach_company_fixture(p)
        grant_operation(p, "annotation.view_project", scope="self")
    grant_operation(pm_person, "annotation.view_operating_reports", scope="self")
    grant_operation(pm_person, "annotation.view_operating_cost", scope="self")
    grant_operation(pm_person, "annotation.view_project_cost_details", scope="self")

    w_std, _ = _create_employee(
        org,
        "CG-AC17-STD",
        "项目标准员",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2027, 1, 1),
    )
    w_spc, _ = _create_employee(
        org,
        "CG-AC17-SPC",
        "项目特训员",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2027, 1, 1),
    )
    _mk_profile(
        fin_user,
        org,
        person_id=w_std.pk,
        effective_from=date(2027, 1, 1),
        p_amount=Decimal("5500.00"),
    )
    _mk_profile(
        fin_user,
        org,
        person_id=w_spc.pk,
        effective_from=date(2027, 1, 1),
        p_amount=Decimal("4500.00"),
    )
    payroll_services.create_special_cost_plan(
        fin_user,
        w_spc.pk,
        plan_name="特训单价",
        label="特训-AC17",
        daily_rate=Decimal("220.00"),
        effective_from=date(2027, 1, 1),
        effective_to=date(2027, 1, 31),
        note="项目特训价测试",
    )

    customer, _ = Customer.objects.get_or_create(
        customer_code="CUST_AC17", defaults={"customer_name": "项目隔离客户"}
    )
    project = Project.objects.create(
        project_code="PROJ-AC17",
        project_name="AC17测试项目",
        pm=pm_person,
        customer=customer,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        status="OPERATING",
        started_on=date(2027, 1, 1),
        ended_on=date(2027, 1, 31),
    )
    ProjectRoleAssignment.objects.create(project=project, person=pa_person, role="PA")
    ProjectRoleAssignment.objects.create(project=project, person=qa_person, role="QA")
    ProjectMember.objects.create(
        project=project,
        person=w_std,
        member_type=ProjectMember.MemberType.INTERNAL,
        status="ACTIVE",
        joined_at=datetime(2027, 1, 1, tzinfo=UTC),
    )
    ProjectMember.objects.create(
        project=project,
        person=w_spc,
        member_type=ProjectMember.MemberType.INTERNAL,
        status="ACTIVE",
        joined_at=datetime(2027, 1, 1, tzinfo=UTC),
    )

    # 项目成员身份本身不给成本权限，PM 获得成本转授权后 PA / QA 才能读取日单价。
    url = f"/api/v1/annotation-projects/projects/{project.pk}/personnel"
    for user in (pa_user, qa_user):
        response = _sign_in(user).get(url)
        assert response.status_code == 200
        assert all(row["roster_cost"] is None for row in response.json())

    delegation = grant_operation(pm_person, "annotation.delegate_project_member_cost", scope="self")
    for u in (pm_user, pa_user, qa_user):
        cli = _sign_in(u)
        resp = cli.get(url)
        assert resp.status_code == 200
        raw_text = resp.content.decode("utf-8")
        assert "5500" not in raw_text
        assert "4500" not in raw_text
        by_pid = {row["person_id"]: row for row in resp.json() if row.get("person_id")}
        assert by_pid[w_std.pk]["monthly_cost_label"]["label"] == "L1"
        assert by_pid[w_std.pk]["roster_cost"]["daily_rate"] == "407.15"
        assert by_pid[w_spc.pk]["monthly_cost_label"]["label"] == "特训-AC17"
        assert by_pid[w_spc.pk]["roster_cost"]["daily_rate"] == "220.00"

    delegation.delete()
    for user in (pa_user, qa_user):
        response = _sign_in(user).get(url)
        assert response.status_code == 200
        assert all(row["roster_cost"] is None for row in response.json())

    # 非本项目 PM 返回 403/404
    ext_cli = _sign_in(other_pm_user)
    ext_resp = ext_cli.get(url)
    assert ext_resp.status_code in (403, 404)


# ===========================================================================
# AC18: 异步项目重算失败保底原值 + 仅财务可重试（PMO/HR-Comp 403）+ 重试幂等不双计
# ===========================================================================


def test_ac18_recalculation_failure_preserves_cost_and_finance_only_retry(settings, monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: datetime(2027, 2, 1, tzinfo=UTC))
    fin_user, _, fin_client = _make_finance_actor(settings, "ac18")
    _, _, hrc_client = _make_hr_comp_actor(settings, "ac18")
    _, _, pmo_client = _make_pmo_actor(settings, "ac18")
    org = _setup_org_and_mappings("ac18")

    worker, _ = _create_employee(
        org,
        "CG-AC18-1",
        "重算测试员",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2027, 1, 1),
    )
    _mk_profile(
        fin_user,
        org,
        person_id=worker.pk,
        effective_from=date(2027, 1, 1),
        p_amount=Decimal("5500.00"),
    )
    proj, report = _make_weekly_report(
        fin_user, org["company"], worker, code="AC18-JAN", work_date=date(2027, 1, 12), hours=8
    )
    assert _project_cost_total(fin_client, proj.pk) == Decimal("407.15")

    # 1. 将 2027-01 改为 L2(457.73)，模拟重算器抛出异常 -> 重算任务标 FAILED，周报保留原值 407.15
    w_ver = monthly_cost_labels([worker.pk], date(2027, 1, 1))[worker.pk]["version"]
    upd_resp = fin_client.put(
        f"/api/v1/hr/people/{worker.pk}/monthly-cost-label",
        {
            "month": "2027-01-01",
            "label": "L2",
            "expected_version": w_ver,
            "reason": "验证重算失败保底与重试",
        },
        content_type="application/json",
    )
    assert upd_resp.status_code == 200
    report.refresh_from_db()
    with patch(
        "modules.annotation.use_cases.operations.recalculation.calculate_report",
        side_effect=RuntimeError("simulated recalc failure"),
    ):
        assert recalculate_operating_report(report.pk, report.desired_version) == "FAILED"

    recalc = (
        PositionCostRecalculation.objects.filter(kind="MONTHLY_LABEL")
        .order_by("-created_at")
        .first()
    )
    assert recalc is not None
    lst = fin_client.get("/api/v1/payroll/cost-grade-center/recalculations", {"status": "FAILED"})
    assert lst.status_code == 200
    assert any(r["change_id"] == str(recalc.change_id) for r in lst.json()["items"])
    assert _project_cost_total(fin_client, proj.pk) == Decimal("407.15")

    # 2. PMO 与人事运营与薪酬调用重试均返回 403
    assert (
        pmo_client.post(
            f"/api/v1/payroll/cost-grade-center/recalculations/{recalc.change_id}/retry"
        ).status_code
        == 403
    )
    assert (
        hrc_client.post(
            f"/api/v1/payroll/cost-grade-center/recalculations/{recalc.change_id}/retry"
        ).status_code
        == 403
    )

    # 3. 财务执行重试 -> generation+1，随后重算 -> SUCCEEDED，周报精准更新为 457.73
    retry_resp = fin_client.post(
        f"/api/v1/payroll/cost-grade-center/recalculations/{recalc.change_id}/retry"
    )
    assert retry_resp.status_code == 200
    assert retry_resp.json()["generation"] == 2
    report.refresh_from_db()
    assert recalculate_operating_report(report.pk, report.desired_version) in {
        "SUCCEEDED",
        "CURRENT",
    }
    assert _project_cost_total(fin_client, proj.pk) == Decimal("457.73")

    lst_ok = fin_client.get(
        "/api/v1/payroll/cost-grade-center/recalculations", {"status": "SUCCEEDED"}
    )
    assert any(r["change_id"] == str(recalc.change_id) for r in lst_ok.json()["items"])


# ===========================================================================
# Wave 1 审计 P1-1 ~ P1-6 与 P2 专项回归测试
# ===========================================================================


def test_p1_1_reevaluation_salary_masking_and_publish_no_store(settings):
    """P1-1: 无 payroll.view_salary_profiles 者在 preview/detail/publish 严格隐藏薪资与 M≠0，
    且 publish 响应带 Cache-Control: private, no-store。
    """
    fin_user, _, fin_client = _make_finance_actor(settings, "p11")
    org = _setup_org_and_mappings("p11")

    # 构造仅持标准管理 + 发布权限、无 payroll.view_salary_profiles 的独立账号
    no_sal_user, no_sal_person = create_ready_actor(settings, suffix="p11-nosal")
    attach_company_fixture(no_sal_person)
    for code in (
        "payroll.view_cost_grade_standards",
        "payroll.manage_cost_grade_standards",
        "payroll.view_cost_grade_mappings",
        "payroll.publish_cost_grade_reevaluation",
    ):
        grant_operation(no_sal_person, code, scope="all")
    no_sal_client = _sign_in(no_sal_user)

    emp, _ = _create_employee(
        org,
        "CG-P11-1",
        "隔离测试专员",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2027, 1, 1),
    )
    _mk_profile(
        fin_user,
        org,
        person_id=emp.pk,
        effective_from=date(2027, 1, 1),
        p_amount=Decimal("4850.00"),
        m_amount=Decimal("200.00"),
    )

    prev_resp = no_sal_client.post(
        "/api/v1/payroll/cost-grade-center/reevaluations/preview",
        {
            "target_month": "2027-02",
            "mode": "RULE_CHANGE",
            "draft_standards": [
                {"label": "L0", "salary_upper": 5100},
                {"label": "L1", "salary_lower": 5101},
            ],
        },
        content_type="application/json",
    )
    assert prev_resp.status_code == 200
    assert "no-store" in prev_resp["Cache-Control"]
    prev_data = prev_resp.json()
    emp_prev = next(i for i in prev_data["items"] if i["person_id"] == emp.pk)
    assert emp_prev["salary_basis"] is None
    assert emp_prev["specialist_m_nonzero"] is False

    # 无薪资权限查 detail 同样脱敏；有薪资权限查 detail 可见明文与 M≠0
    det_no_sal = no_sal_client.get(
        f"/api/v1/payroll/cost-grade-center/reevaluations/{prev_data['id']}"
    )
    assert det_no_sal.status_code == 200
    emp_det_no_sal = next(i for i in det_no_sal.json()["items"] if i["person_id"] == emp.pk)
    assert emp_det_no_sal["salary_basis"] is None
    assert emp_det_no_sal["specialist_m_nonzero"] is False

    det_fin = fin_client.get(f"/api/v1/payroll/cost-grade-center/reevaluations/{prev_data['id']}")
    assert det_fin.status_code == 200
    emp_det_fin = next(i for i in det_fin.json()["items"] if i["person_id"] == emp.pk)
    assert emp_det_fin["salary_basis"] == "5050.00"
    assert emp_det_fin["specialist_m_nonzero"] is True

    # publish 响应同样脱敏并强制带 private, no-store
    pub_resp = no_sal_client.post(
        f"/api/v1/payroll/cost-grade-center/reevaluations/{prev_data['id']}/publish",
        {
            "preview_digest": prev_data["preview_digest"],
            "reason": "无薪资查看权限发布脱敏回归",
            "confirm_high_risk": True,
        },
        content_type="application/json",
    )
    assert pub_resp.status_code == 200
    assert "no-store" in pub_resp["Cache-Control"]
    emp_pub = next(i for i in pub_resp.json()["items"] if i["person_id"] == emp.pk)
    assert emp_pub["salary_basis"] is None
    assert emp_pub["specialist_m_nonzero"] is False


def test_p1_2_cli_publish_requires_session_confirmation():
    """P1-2: 高风险发布 CLI 命令必须声明 confirmation_mode='session'。"""
    pub_spec = next(
        spec
        for spec in payroll_services.cli_operations()
        if spec.command_id == "payroll.cost-grade-center.reevaluations.publish"
    )
    assert pub_spec.confirmation_mode == "session"


def test_p1_3_consecutive_special_plans_sweep_idempotent(settings):
    """P1-3: Plan 1 到期紧接 Plan 2 生效时，每日巡检只切一次，次日及后续巡检零重复日志与审计。"""
    fin_user, _, _ = _make_finance_actor(settings, "p13")
    org = _setup_org_and_mappings("p13")

    emp, _ = _create_employee(
        org,
        "CG-P13-1",
        "连续方案员",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2026, 12, 1),
    )
    _mk_profile(
        fin_user,
        org,
        person_id=emp.pk,
        effective_from=date(2026, 12, 1),
        p_amount=Decimal("4500.00"),
    )
    payroll_services.create_special_cost_plan(
        fin_user,
        emp.pk,
        plan_name="连续特训一期",
        label="特训-P13-1",
        daily_rate=Decimal("210.00"),
        effective_from=date(2027, 1, 1),
        effective_to=date(2027, 1, 31),
        note="第一期",
    )
    payroll_services.create_special_cost_plan(
        fin_user,
        emp.pk,
        plan_name="连续特训二期",
        label="特训-P13-2",
        daily_rate=Decimal("230.00"),
        effective_from=date(2027, 2, 1),
        effective_to=date(2027, 2, 28),
        note="第二期",
    )

    r1 = payroll_services.sweep_expired_special_cost_plans(as_of=date(2027, 2, 1))
    assert r1["processed"] == 1
    assert monthly_cost_labels([emp.pk], date(2027, 2, 1))[emp.pk]["label"] == "特训-P13-2"

    logs_after_day1 = PayrollCostGradeLog.objects.filter(person=emp).count()
    audits_after_day1 = BusinessOperation.objects.filter(
        action="payroll_special_cost_plan.expired_reverted"
    ).count()

    # 次日及第三日重跑必须被 ~Exists 与幂等检查完全跳过，不再重复插日志或审计
    r2 = payroll_services.sweep_expired_special_cost_plans(as_of=date(2027, 2, 2))
    r3 = payroll_services.sweep_expired_special_cost_plans(as_of=date(2027, 2, 3))
    assert r2["processed"] == 0 and r2["skipped"] == 0
    assert r3["processed"] == 0 and r3["skipped"] == 0
    assert PayrollCostGradeLog.objects.filter(person=emp).count() == logs_after_day1
    assert (
        BusinessOperation.objects.filter(
            action="payroll_special_cost_plan.expired_reverted"
        ).count()
        == audits_after_day1
    )


def test_p1_4_deactivate_expired_or_inactive_409_and_pending_preserves_current_month(
    settings, monkeypatch
):
    """P1-4: 已到期/已停用方案不可停用（409）；停用未来待生效方案仅清理目标月，不触碰当前月。"""
    monkeypatch.setattr(timezone, "now", lambda: datetime(2027, 1, 15, tzinfo=UTC))
    fin_user, _, fin_client = _make_finance_actor(settings, "p14")
    org = _setup_org_and_mappings("p14")

    emp, _ = _create_employee(
        org,
        "CG-P14-1",
        "停用保护员",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2026, 12, 1),
    )
    _mk_profile(
        fin_user,
        org,
        person_id=emp.pk,
        effective_from=date(2026, 12, 1),
        p_amount=Decimal("5500.00"),
    )

    # 1. 已到期方案（2026-12-01..2026-12-31，today=2027-01-15）调用停用返回 409
    exp_plan = PayrollSpecialCostPlan.objects.create(
        person=emp,
        plan_name="历史已到期方案",
        label="历史特训",
        daily_rate=Decimal("200.00"),
        effective_from=date(2026, 12, 1),
        effective_to=date(2026, 12, 31),
        is_active=True,
        version=1,
        created_by=fin_user,
        updated_by=fin_user,
    )
    r_exp = fin_client.post(
        f"/api/v1/payroll/profiles/{emp.pk}/special-cost-plans/{exp_plan.pk}/deactivate",
        {"reason": "尝试停用已到期方案", "expected_version": 1},
        content_type="application/json",
    )
    assert r_exp.status_code == 409

    # 2. 创建当前生效方案（2027-01）+ 未来待生效方案（2027-02）
    payroll_services.create_special_cost_plan(
        fin_user,
        emp.pk,
        plan_name="一月生效方案",
        label="一月特训",
        daily_rate=Decimal("240.00"),
        effective_from=date(2027, 1, 1),
        effective_to=date(2027, 1, 31),
        note="当月特训",
    )
    future_plan_dict = payroll_services.create_special_cost_plan(
        fin_user,
        emp.pk,
        plan_name="二月待生效方案",
        label="二月特训",
        daily_rate=Decimal("260.00"),
        effective_from=date(2027, 2, 1),
        effective_to=date(2027, 2, 28),
        note="未来待生效",
    )
    jan_before = monthly_cost_labels([emp.pk], date(2027, 1, 1))[emp.pk]
    assert jan_before["label"] == "一月特训"

    # 停用未来待生效方案 -> 2027-02 回退 L1，2027-01（当月）纹丝不动（版本与标签均未变）
    r_fut = fin_client.post(
        f"/api/v1/payroll/profiles/{emp.pk}/special-cost-plans/{future_plan_dict['id']}/deactivate",
        {"reason": "取消二月待生效特训计划", "expected_version": future_plan_dict["version"]},
        content_type="application/json",
    )
    assert r_fut.status_code == 200
    jan_after = monthly_cost_labels([emp.pk], date(2027, 1, 1))[emp.pk]
    assert jan_after["label"] == "一月特训"
    assert jan_after["version"] == jan_before["version"]
    assert monthly_cost_labels([emp.pk], date(2027, 2, 1))[emp.pk]["label"] == "L1"

    # 3. 对已停用方案再次停用（即使传入最新 version）返回 409
    r_again = fin_client.post(
        f"/api/v1/payroll/profiles/{emp.pk}/special-cost-plans/{future_plan_dict['id']}/deactivate",
        {"reason": "重复停用测试", "expected_version": r_fut.json()["version"]},
        content_type="application/json",
    )
    assert r_again.status_code == 409


def test_p1_5_mid_month_special_plan_protected_across_f03_f04_f05(settings, monkeypatch):
    """P1-5: 月中起效特殊方案（2027-02-10..2027-02-28）在 F03/F04/F05 中按月区间重叠受保护。"""
    fin_user, _, fin_client = _make_finance_actor(settings, "p15")
    org = _setup_org_and_mappings("p15")

    emp, assign = _create_employee(
        org,
        "CG-P15-1",
        "月中特训员",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2027, 1, 1),
    )
    prof = _mk_profile(
        fin_user,
        org,
        person_id=emp.pk,
        effective_from=date(2027, 1, 1),
        p_amount=Decimal("5050.00"),
    )
    payroll_services.create_special_cost_plan(
        fin_user,
        emp.pk,
        plan_name="月中起效特训",
        label="月中特训-P15",
        daily_rate=Decimal("250.00"),
        effective_from=date(2027, 2, 10),
        effective_to=date(2027, 2, 28),
        note="月中起效",
    )
    assert monthly_cost_labels([emp.pk], date(2027, 2, 1))[emp.pk]["label"] == "月中特训-P15"

    # 按整月计价，2 月 5 日查询也应与 2 月项目一致。
    with monkeypatch.context() as clock:
        clock.setattr(timezone, "now", lambda: datetime(2027, 2, 5, tzinfo=UTC))
        grade = payroll_services.payroll_profile_detail(fin_user, emp.pk)["cost_grade"]
        assert grade["effective_label"] == "月中特训-P15"
        assert grade["daily_rate"] == "250.00"
        assert grade["source_mode"] == "SPECIAL_PLAN"
        special = payroll_services.list_payroll_profiles(fin_user, cost_label="月中特训-P15")
        assert special["items"][0]["person_id"] == emp.pk
        assert special["items"][0]["cost_source_mode"] == "SPECIAL_PLAN"

    # 1. F03 规则重评（target_month=2027-02）识别并保护月中特训方案
    prev = fin_client.post(
        "/api/v1/payroll/cost-grade-center/reevaluations/preview",
        {
            "target_month": "2027-02",
            "mode": "RULE_CHANGE",
            "draft_standards": [
                {"label": "L0", "salary_upper": 5100},
                {"label": "L1", "salary_lower": 5101},
            ],
        },
        content_type="application/json",
    )
    assert prev.status_code == 200
    emp_row = next(i for i in prev.json()["items"] if i["person_id"] == emp.pk)
    assert emp_row["special_plan_preserved"] is True
    assert emp_row["after_label"] == "月中特训-P15"

    # 2. F04 薪资变更在 2027-02-01 生效，不得覆写 2027-02 月中特训方案
    payroll_services.create_payroll_profile_version(
        fin_user,
        emp.pk,
        effective_from=date(2027, 2, 1),
        change_type=PayrollProfileVersion.ChangeType.MANUAL_ADJUSTMENT,
        expected_version=prof["version"],
        p_amount=Decimal("7500.00"),
        reason="二月调薪测试保护",
    )
    assert monthly_cost_labels([emp.pk], date(2027, 2, 1))[emp.pk]["label"] == "月中特训-P15"
    # 到期次月（2027-03）后台回退已自动同步为最新 L3
    assert monthly_cost_labels([emp.pk], date(2027, 3, 1))[emp.pk]["label"] == "L3"

    # 3. F05 调岗在 2027-02-01 生效，同样不得覆写 2027-02 月中特训方案
    replace_assignment(
        actor=fin_user,
        person=emp,
        current=assign,
        company=org["company"],
        department=org["delivery_sub"],
        position=org["positions"]["pa"],
        manager=None,
        date=date(2027, 2, 1),
        reason="二月调岗PA测试保护",
    )
    assert monthly_cost_labels([emp.pk], date(2027, 2, 1))[emp.pk]["label"] == "月中特训-P15"
    assert monthly_cost_labels([emp.pk], date(2027, 3, 1))[emp.pk]["label"] == "PA"

    # 人工纠错已替换月记录，原特殊方案不能再覆盖档案查询结果。
    monkeypatch.setattr(timezone, "now", lambda: datetime(2027, 2, 15, tzinfo=UTC))
    _, _, pmo_client = _make_pmo_actor(settings, "p15correct")
    current = monthly_cost_labels([emp.pk], date(2027, 2, 1))[emp.pk]
    correction = pmo_client.put(
        f"/api/v1/hr/people/{emp.pk}/monthly-cost-label",
        {
            "month": "2027-02-01",
            "label": "L1",
            "expected_version": current["version"],
            "reason": "核对后按常规档位计价",
        },
        content_type="application/json",
    )
    assert correction.status_code == 200
    corrected = payroll_services.payroll_profile_detail(fin_user, emp.pk)["cost_grade"]
    assert corrected["effective_label"] == "L1"
    assert corrected["source_mode"] == "MANUAL_OVERRIDE"
    assert corrected["special_plan_id"] is None
    assert corrected["daily_rate"] == "407.15"
    assert payroll_services.list_payroll_profiles(fin_user, cost_label="月中特训-P15")["total"] == 0
    matching = payroll_services.list_payroll_profiles(fin_user, cost_label="L1")
    assert matching["items"][0]["cost_source_mode"] == "MANUAL_OVERRIDE"


def test_p1_6_and_p2_guards_conflict_sanitized_reason_manual_and_mapping_order(settings):
    """P1-6 + P2 回归：地点冲突保留主档、F04 脱敏原因、同月 MANUAL 保护、
    映射倒序去重与 plan_name 64 字限制。
    """
    fin_user, _, fin_client = _make_finance_actor(settings, "p16")
    _, _, pmo_client = _make_pmo_actor(settings, "p16")
    _, _, ohr_client = _make_ordinary_hr_actor(settings, "p16")
    org = _setup_org_and_mappings("p16")

    # 1. P1-6: 线下实习生切线上冲突后触发 F04 薪资版本变更，主档 current_cost_label 保留不清空
    intern, _ = _create_employee(
        org,
        "CG-P16-INT",
        "冲突保护实习生",
        dept=org["delivery_sub"],
        position=org["positions"]["intern_offline"],
        effective_from=date(2027, 1, 1),
        employment_type="INTERN",
        work_location=org["loc_offline"],
    )
    d_int = _mk_profile(
        fin_user,
        org,
        person_id=intern.pk,
        effective_from=date(2027, 1, 1),
        p_amount=Decimal("3000.00"),
    )
    assert d_int["cost_grade"]["standard_label"] == "线下实习生"
    intern.work_location_ref = org["loc_online"]
    intern.work_location = org["loc_online"].name
    intern.save(update_fields=["work_location_ref", "work_location"])
    # 同步主任职工作地点为线上制造冲突
    EmploymentAssignment.objects.filter(person=intern, is_primary=True).update(
        work_location=org["loc_online"], work_location_name_snapshot=org["loc_online"].name
    )
    d_int2 = payroll_services.create_payroll_profile_version(
        fin_user,
        intern.pk,
        effective_from=date(2027, 2, 1),
        change_type=PayrollProfileVersion.ChangeType.MANUAL_ADJUSTMENT,
        expected_version=d_int["version"],
        p_amount=Decimal("3200.00"),
        reason="实习生津贴微调",
    )
    assert d_int2["cost_grade"]["standard_label"] == "线下实习生"

    # 2. P2: F04 固定脱敏文案不透传 HR 薪资备注；且同月 MANUAL 人工值不被 F04 覆写
    spec, _ = _create_employee(
        org,
        "CG-P16-SPEC",
        "脱敏与人工保护员",
        dept=org["delivery_sub"],
        position=org["positions"]["specialist"],
        effective_from=date(2027, 1, 1),
    )
    d_spec = _mk_profile(
        fin_user,
        org,
        person_id=spec.pk,
        effective_from=date(2027, 1, 1),
        p_amount=Decimal("4500.00"),
        reason="机密谈薪备注-老板特批底薪4500元",
    )
    tl_ohr = ohr_client.get(f"/api/v1/payroll/cost-grade-center/people/{spec.pk}/timeline")
    assert tl_ohr.status_code == 200
    tl_data = tl_ohr.json()
    import json

    tl_text = json.dumps(tl_data, ensure_ascii=False)
    assert "机密谈薪备注" not in tl_text
    assert "4500" not in tl_text
    assert tl_data["items"][0]["reason"] == "薪资档案版本 v1 触发自动定级"

    # PMO 人工覆盖 2027-02 = L4 -> 同月 2027-02-01 调薪不覆写，次月 2027-03-01 正常更新
    feb_ver = monthly_cost_labels([spec.pk], date(2027, 2, 1))[spec.pk]["version"]
    man = pmo_client.put(
        f"/api/v1/hr/people/{spec.pk}/monthly-cost-label",
        {
            "month": "2027-02-01",
            "label": "L4",
            "expected_version": feb_ver,
            "reason": "二月业务人工锁定L4档",
        },
        content_type="application/json",
    )
    assert man.status_code == 200
    d_spec2 = payroll_services.create_payroll_profile_version(
        fin_user,
        spec.pk,
        effective_from=date(2027, 2, 1),
        change_type=PayrollProfileVersion.ChangeType.MANUAL_ADJUSTMENT,
        expected_version=d_spec["version"],
        p_amount=Decimal("5500.00"),
        reason="二月常规调薪",
    )
    assert monthly_cost_labels([spec.pk], date(2027, 2, 1))[spec.pk]["label"] == "L4"

    payroll_services.create_payroll_profile_version(
        fin_user,
        spec.pk,
        effective_from=date(2027, 3, 1),
        change_type=PayrollProfileVersion.ChangeType.MANUAL_ADJUSTMENT,
        expected_version=d_spec2["version"],
        p_amount=Decimal("6500.00"),
        reason="三月常规调薪",
    )
    assert monthly_cost_labels([spec.pk], date(2027, 2, 1))[spec.pk]["label"] == "L4"
    assert monthly_cost_labels([spec.pk], date(2027, 3, 1))[spec.pk]["label"] == "L2"

    # 3. P2: 同岗位 [is_active=False, is_active=True] 倒序重复映射拦截（422）
    dup_rev = fin_client.post(
        "/api/v1/payroll/cost-grade-center/mappings/validate",
        {
            "month": "2027-02",
            "mappings": [
                {
                    "position_id": org["positions"]["qc_eng"].pk,
                    "path_type": "PROFESSIONAL_BAND",
                    "target_label": "",
                    "location_mode": "ANY",
                    "is_active": False,
                },
                {
                    "position_id": org["positions"]["qc_eng"].pk,
                    "path_type": "PROFESSIONAL_BAND",
                    "target_label": "",
                    "location_mode": "ANY",
                    "is_active": True,
                },
            ],
        },
        content_type="application/json",
    )
    assert dup_rev.status_code == 422

    # 4. P2: plan_name 超过 64 字在 Schema 层直接返回 422
    long_name = fin_client.post(
        f"/api/v1/payroll/profiles/{spec.pk}/special-cost-plans",
        {
            "plan_name": "超" * 65,
            "label": "特训-长名",
            "daily_rate": "200.00",
            "effective_from": "2027-04-01",
            "effective_to": "2027-04-30",
            "note": "超长名称测试",
        },
        content_type="application/json",
    )
    assert long_name.status_code == 422


def test_r51_fn01_cutover_calibration_rejects_2026_12_in_preview_and_publish(settings):
    """R51-FN-01: 上线存量校准仅允许 2027-01 及以后月份，2026-12 在试算与发布端均返回 422。"""
    from modules.payroll.models import CostGradeReevaluationBatch

    fin_user, _, fin_client = _make_finance_actor(settings, "r51fn01")
    _setup_org_and_mappings("r51fn01")

    expected_msg = "上线存量校准仅支持从 2027-01 及以后月份生效，禁止回改 2026-12 历史账"

    prev_dec = fin_client.post(
        "/api/v1/payroll/cost-grade-center/reevaluations/preview",
        {"target_month": "2026-12", "mode": "CUTOVER_CALIBRATION"},
        content_type="application/json",
    )
    assert prev_dec.status_code == 422
    assert expected_msg in prev_dec.json().get("detail", "")

    # 兜底校验：即便库内存在历史 PREVIEW 批次，publish 同样返回 422
    legacy_batch = CostGradeReevaluationBatch.objects.create(
        target_month=date(2026, 12, 1),
        mode=CostGradeReevaluationBatch.Mode.CUTOVER_CALIBRATION,
        status=CostGradeReevaluationBatch.Status.PREVIEW,
        preview_digest="a" * 64,
        draft_payload={},
        previewed_by=fin_user,
    )
    pub_dec = fin_client.post(
        f"/api/v1/payroll/cost-grade-center/reevaluations/{legacy_batch.pk}/publish",
        {
            "preview_digest": legacy_batch.preview_digest,
            "reason": "尝试回改2026-12历史账",
            "confirm_high_risk": True,
        },
        content_type="application/json",
    )
    assert pub_dec.status_code == 422
    assert expected_msg in pub_dec.json().get("detail", "")


def test_r51_fn02_mappings_returns_default_delivery_departments_for_custom_scope(settings):
    """R51-FN-02: 自定义范围发布后 get_cost_grade_mappings 仍返回 default_delivery_departments。"""
    _, _, fin_client = _make_finance_actor(settings, "r51fn02")
    org = _setup_org_and_mappings("r51fn02")

    # 在 2027-01 发布自定义交付部门范围（改为仅含 func_root）
    prev = fin_client.post(
        "/api/v1/payroll/cost-grade-center/reevaluations/preview",
        {
            "target_month": "2027-01",
            "mode": "RULE_CHANGE",
            "draft_delivery_departments": [
                {"organization_id": org["func_root"].pk, "include_descendants": False}
            ],
        },
        content_type="application/json",
    )
    assert prev.status_code == 200
    p_data = prev.json()
    pub = fin_client.post(
        f"/api/v1/payroll/cost-grade-center/reevaluations/{p_data['id']}/publish",
        {
            "preview_digest": p_data["preview_digest"],
            "reason": "测试发布自定义交付部门范围",
            "confirm_high_risk": True,
        },
        content_type="application/json",
    )
    assert pub.status_code == 200

    res = fin_client.get("/api/v1/payroll/cost-grade-center/mappings", {"month": "2027-01"})
    assert res.status_code == 200
    body = res.json()
    assert body["scope_effective_month"] == "2027-01"
    assert [d["organization_id"] for d in body["delivery_departments"]] == [org["func_root"].pk]
    assert body["default_delivery_departments"] == [
        {
            "organization_id": org["delivery_root"].pk,
            "organization_name": org["delivery_root"].organization_name,
            "include_descendants": True,
        }
    ]

    # 当组织树中无默认交付部门时返回空列表 []
    org["delivery_root"].deleted_at = timezone.now()
    org["delivery_root"].save(update_fields=["deleted_at"])
    res_empty = fin_client.get("/api/v1/payroll/cost-grade-center/mappings", {"month": "2027-01"})
    assert res_empty.status_code == 200
    assert res_empty.json()["default_delivery_departments"] == []


def test_default_delivery_department_matches_name_with_whitespace(settings):
    """默认交付部门名称兼容半角/全角空格差异（如「AI 数据交付中心」）。"""
    from modules.payroll.use_cases.cost_grade_mappings import (
        default_delivery_departments_list,
        seed_default_cost_grade_mappings_for_month,
    )

    _, _, fin_client = _make_finance_actor(settings, "deptws")
    company = Organization.objects.create(
        organization_code="CO-DEPTWS",
        organization_name="空格测试公司",
        organization_type="COMPANY",
    )
    spaced_dept = Organization.objects.create(
        organization_code="DEPT-WS-ROOT",
        organization_name="AI 数据交付中心",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
    )
    pm_pos = Position.objects.create(
        position_code="POS-WS-PM",
        position_name="项目经理",
        company=company,
        organization=spaced_dept,
        department=spaced_dept,
    )

    expected_entry = {
        "organization_id": spaced_dept.pk,
        "organization_name": "AI 数据交付中心",
        "include_descendants": True,
    }
    assert expected_entry in default_delivery_departments_list()

    res = fin_client.get("/api/v1/payroll/cost-grade-center/mappings", {"month": "2027-02"})
    assert res.status_code == 200
    assert expected_entry in res.json()["default_delivery_departments"]

    seeded = seed_default_cost_grade_mappings_for_month(date(2027, 3, 1))
    assert seeded["departments"] >= 1
    assert seeded["mappings"] >= 1
    res_seeded = fin_client.get("/api/v1/payroll/cost-grade-center/mappings", {"month": "2027-03"})
    assert res_seeded.status_code == 200
    body_seeded = res_seeded.json()
    assert expected_entry in body_seeded["delivery_departments"]
    assert any(
        m["position_id"] == pm_pos.pk and m["target_label"] == "PM" for m in body_seeded["mappings"]
    )
