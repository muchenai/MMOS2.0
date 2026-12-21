"""P0-2（一期五险实缴原生供数衔接二期 58 列算薪）与 P0-3（锁账前试算快照失活防漏）回归测试。"""

import io
from datetime import date
from decimal import Decimal as D
from uuid import uuid4

import pytest
from ninja.errors import HttpError
from openpyxl import Workbook
from tests.granular_helpers import grant_operation
from tests.test_monthly_salary_batch2 import MONTH, START, payload
from tests.test_monthly_salary_trial import _attendance, _employee
from tests.test_salary_closing import prep
from tests.test_salary_closing import prepared_case as prepared_case

from modules.hr import services as hr
from modules.hr.models import EmploymentAssignment, Person
from modules.payroll import models as m
from modules.payroll import services
from modules.payroll.tests.test_payslip_files import config
from modules.payroll.use_cases.payroll_identity import save_person_identity

pytest_plugins = ["tests.test_monthly_salary_trial"]
pytestmark = pytest.mark.django_db

VALID_ID_FULL = "500103199001011232"
VALID_ID_INTERN = "510104199205062347"
VALID_ID_UPDATED = "500105199508123455"


def _build_cq16_xlsx(rows: list[list[object]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(
        [
            "姓名",
            "证件类型",
            "证件号码",
            "社保经办机构",
            "征收项目",
            "征收品目",
            "费款所属期起",
            "费款所属期止",
            "缴费工资",
            "缴费基数",
            "费率",
            "应缴费额",
        ]
    )
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.mark.parametrize("prepared_case", [("TAX",)], indirect=True)
def test_phase1_social_security_native_ledger_feeds_phase2_monthly_salary_and_closing(
    prepared_case, identity, settings
):
    user, p, _, _ = prepared_case
    for code in (
        "view_social_security",
        "manage_social_security",
        "view_salary_profiles",
        "manage_salary_profiles",
    ):
        grant_operation(identity[1], "payroll." + code, scope="all")

    # 移除静态配置中的 insurance 发布件，验证真实生产零静态 JSON 下的一期五险原生供数闭环
    settings.PAYROLL_MONTHLY_SOURCE_RELEASES[MONTH].pop("insurance", None)
    save_person_identity(person_id=p.pk, id_number=VALID_ID_FULL, actor=user)
    profile = m.PayrollPersonProfile.objects.get(person=p)
    entity = profile.payroll_entity
    m.PayrollSocialSecurityProfile.objects.create(
        person=p,
        payroll_entity=entity,
        city="重庆",
        start_month=date(2026, 10, 1),
        contribution_base=D("5000.00"),
        status=m.PayrollSocialSecurityProfile.Status.INSURED,
    )

    # 同时新增一名非参保日薪实习生，核验一期五险对账通过后非参保人员自动获得 0.00 核定行而非缺项阻断
    cycle = m.PayrollAttendanceCycle.objects.get(month=START)
    intern, intern_ver = _employee(
        identity[2], no="MCE-SYN-INTERN-P02", employment="INTERN", unit="DAILY"
    )
    intern_ver.payroll_entity = entity
    intern_ver.payroll_entity_name_snapshot = entity.name
    intern_ver.p_amount = D("120.00")
    intern_ver.a_amount = D("0.00")
    intern_ver.m_amount = D("0.00")
    intern_ver.save()
    _attendance(
        intern,
        cycle,
        m=21,
        leave_annual_days=0,
        functional_source="RESIGNED_EXCEL_IMPORT",
        feishu_details_json={"annual_leave_observed": True},
    )
    save_person_identity(person_id=intern.pk, id_number=VALID_ID_INTERN, actor=user)
    hr.switch_person_payroll_bank_card(
        intern.pk,
        bank_name="招商银行",
        branch_name="重庆支行",
        account_number="6225880000001234",
    )
    # 为实习生补齐当月 benefits/training/performance/tax/fund/adjustment 事实
    for group_key, row_data in (
        (
            "benefits",
            {
                "AJ": "0.00",
                "AK": "0.00",
                "commute_eligible": False,
                "retention_eligible": False,
                "trainee_eligible": False,
                "special_details": [],
            },
        ),
        ("training", {"AO": "0.00", "payable_ids": []}),
        ("performance", {"AH": "0.00", "AI": "0.00"}),
    ):
        from tests.test_salary_closing import release

        existing_manifest = settings.PAYROLL_MONTHLY_SOURCE_RELEASES[MONTH][group_key]
        from modules.payroll.use_cases.monthly_source_releases import _load

        loaded = _load(group_key, MONTH, existing_manifest)
        merged_rows = {str(k): v for k, v in loaded["rows"].items()}
        merged_rows[str(intern.pk)] = row_data
        release(settings, group_key, {"rows": merged_rows})
    settings.PAYROLL_CLOSE_CONFIG["periods"][MONTH]["fund_not_applicable"] = {
        "fee_month": MONTH,
        "source_ref": "intern-no-fund",
        "person_ids": [intern.pk],
    }
    services.save_monthly_adjustment(user, intern.pk, **payload())
    for target_pid, ref in ((p.pk, "WAIVE-FULL-01"), (intern.pk, "WAIVE-INTERN-01")):
        services.set_tax_waiver(
            user,
            month=MONTH,
            person_id=target_pid,
            reason="合成免税额内豁免以聚焦五险供数",
            authority_ref=ref,
            active=True,
            expected_revision=services.close_dashboard(user, month=MONTH)["revision"],
            idempotency_key=uuid4(),
        )

    # 1. 未导入一期五险前：insurance 为 NOT_PUBLISHED，AW/AX/AY 为 None，prepare_salary 409 阻断
    trial_before = {
        r["person_id"]: r for r in services.monthly_salary_trial(user, month=MONTH)["items"]
    }
    assert trial_before[p.pk]["columns"]["AW"] is None
    with pytest.raises(HttpError) as exc_before:
        prep(user)
    assert exc_before.value.status_code == 409

    # 2. 导入一期五险实缴（故意将姓名写成“合成错名”触发未解决的 NAME_MISMATCH 预警 -> 仍阻断发布）
    mismatch_xlsx = _build_cq16_xlsx(
        [
            [
                "合成错名",
                "居民身份证",
                VALID_ID_FULL,
                "两江社保",
                "社会保险费",
                "基本养老保险(个人)",
                "2026-12-01",
                "2026-12-31",
                5000,
                5000,
                0.08,
                400,
            ],
            [
                "合成错名",
                "居民身份证",
                VALID_ID_FULL,
                "两江社保",
                "社会保险费",
                "基本医疗保险(个人)",
                "2026-12-01",
                "2026-12-31",
                5000,
                5000,
                0.02,
                100,
            ],
            [
                "合成错名",
                "居民身份证",
                VALID_ID_FULL,
                "两江社保",
                "社会保险费",
                "大额医疗互助(个人)",
                "2026-12-01",
                "2026-12-31",
                5000,
                5000,
                0.001,
                5,
            ],
            [
                "合成错名",
                "居民身份证",
                VALID_ID_FULL,
                "两江社保",
                "社会保险费",
                "失业保险(个人)",
                "2026-12-01",
                "2026-12-31",
                5000,
                5000,
                0.005,
                25,
            ],
            [
                "合成错名",
                "居民身份证",
                VALID_ID_FULL,
                "两江社保",
                "社会保险费",
                "基本养老保险(单位)",
                "2026-12-01",
                "2026-12-31",
                5000,
                5000,
                0.16,
                800,
            ],
        ]
    )
    imp = services.confirm_social_payment_import(
        user,
        payroll_entity_id=entity.pk,
        default_month=MONTH,
        files=[("2026-12-重庆五险.xlsx", mismatch_xlsx)],
    )
    assert imp["reconciled_alert_count"] == 1
    social_state = services.confirmed_social_for_monthly_salary(month=START, person_ids=[p.pk])
    assert social_state["state"] == "NOT_PUBLISHED"
    with pytest.raises(HttpError) as exc_alert:
        prep(user)
    assert exc_alert.value.status_code == 409

    # 3. 核验关闭预警后，一期五险自动作为 CONFIRMED 原生供数流入 58 列试算与快照归档
    alert = m.PayrollSocialReconciliationAlert.objects.get(fee_month=START, is_resolved=False)
    services.resolve_social_reconciliation_alert(
        user, alert_id=alert.pk, resolve_note="已核验更名曾用名一致"
    )

    pub = services.confirmed_social_for_monthly_salary(month=START, person_ids=[p.pk, intern.pk])
    assert pub["state"] == "CONFIRMED"
    assert pub["rows"][p.pk]["AW"] == "400.00"
    assert pub["rows"][p.pk]["AX"] == "105.00"
    assert pub["rows"][p.pk]["AY"] == "25.00"
    assert pub["rows"][p.pk]["employer_social"] == "800.00"
    assert len(pub["rows"][p.pk]["payment_details"]) == 5
    assert pub["rows"][intern.pk] == {
        "AW": "0.00",
        "AX": "0.00",
        "AY": "0.00",
        "employer_social": "0.00",
        "payment_details": [],
    }

    prep(user)
    close_id = services.materialize_calculated_close(user, month=MONTH)
    snap_rows = {r["person_id"]: r for r in services.locked_salary_snapshot(MONTH)["rows"]}
    assert snap_rows[p.pk]["columns"]["AW"] == "400.00"
    assert snap_rows[p.pk]["columns"]["AX"] == "105.00"
    assert snap_rows[p.pk]["columns"]["AY"] == "25.00"
    assert snap_rows[p.pk]["cost_allocations"][0]["employer_social"] == "800.00"
    assert snap_rows[intern.pk]["columns"]["AW"] == "0.00"
    assert close_id == services.locked_salary_snapshot(MONTH)["id"]


def test_bank_card_switch_and_identity_update_invalidate_prelock_snapshot_and_exports(
    prepared_case, identity, settings
):
    user, p, _, ev = prepared_case
    for code in (
        "view_salary_profiles",
        "manage_salary_profiles",
        "change_payroll_bank_card",
    ):
        grant_operation(identity[1], "payroll." + code, scope="all")
    settings.PAYROLL_FINAL_EXPORT_CONFIG = {
        "BANK": config("BANK", "SHEETS"),
        "TAX": config("TAX", "SHEETS"),
    }

    # 1. 试算核对并生成 V1 发薪底表导出文件（同时物化 V1 CALCULATED_SNAPSHOT）
    prep(user)
    bank_job_v1 = services.payslips.request_export(
        user, month=MONTH, kind="BANK", formal=True, idempotency_key=uuid4()
    )
    services.payslips.render_job(bank_job_v1["id"])
    assert services.payslips.status(user, bank_job_v1["id"], formal=True)["state"] == "READY"
    assert services.locked_salary_snapshot(MONTH)["rows"][0]["columns"]["BC"] == "****0016"

    # 2. 切换发薪银行卡 -> 必须立即撤回 CALCULATED 状态并使旧快照与旧导出文件失效（409 拒下旧卡）
    services.switch_payroll_card(
        user,
        p.pk,
        bank_name="招商银行",
        branch_name="重庆高新支行",
        account_number="6225888888889999",
        reason="原卡挂失换新招行卡",
    )
    assert services.close_dashboard(user, month=MONTH)["state"] == "COLLECTING"
    assert services.close_dashboard(user, month=MONTH)["active_close_id"] is None
    assert services.locked_salary_snapshot(MONTH) is None
    with pytest.raises(HttpError) as exc_bank:
        services.payslips.download(user, bank_job_v1["id"], formal=True)
    assert exc_bank.value.status_code == 409

    # 3. 重新执行算薪核对并生成 V2 报税底表，随后更新员工证件号 -> 同样立即失效 V2 快照与报税导出
    prep(user)
    tax_job_v2 = services.payslips.request_export(
        user, month=MONTH, kind="TAX", formal=True, idempotency_key=uuid4()
    )
    services.payslips.render_job(tax_job_v2["id"])
    assert services.payslips.status(user, tax_job_v2["id"], formal=True)["state"] == "READY"
    snap_v2 = services.locked_salary_snapshot(MONTH)
    assert snap_v2["version"] == 2
    assert snap_v2["rows"][0]["columns"]["BC"] == "****9999"

    # 更新证件号立即撤回 CALCULATED 状态并使已就绪的 V2 导出失效
    services.update_payroll_person_identity(
        user, p.pk, id_number=VALID_ID_UPDATED, reason="核正居民身份证号"
    )
    assert services.close_dashboard(user, month=MONTH)["state"] == "COLLECTING"
    assert services.locked_salary_snapshot(MONTH) is None
    with pytest.raises(HttpError) as exc_tax:
        services.payslips.download(user, tax_job_v2["id"], formal=True)
    assert exc_tax.value.status_code == 409

    # 4. 恢复匹配已确认税单的证件号并走飞书终审正式归档（LOCKED）后，员工再换卡不影响已归档版本
    services.update_payroll_person_identity(
        user, p.pk, id_number="PASS001234", reason="与已核税单证件对齐"
    )
    prepared_v3 = prep(user)
    ev["syn-lock-v3"] = {"digest": prepared_v3["digest"]}
    services.close_salary_month(user, **prepared_v3, approval_ref="syn-lock-v3")
    locked_snap = services.locked_salary_snapshot(MONTH)
    assert locked_snap["version"] == 3 and locked_snap["rows"][0]["columns"]["BC"] == "****9999"
    services.switch_payroll_card(
        user,
        p.pk,
        bank_name="中国建设银行",
        branch_name="观音桥支行",
        account_number="6217000000005555",
        reason="归档后次月换卡",
    )
    assert services.locked_salary_snapshot(MONTH)["rows"][0]["columns"]["BC"] == "****9999"


def test_line_segment_and_profile_creation_withdraw_calculated_draft(
    prepared_case, identity, settings
):
    user, p, _, _ = prepared_case
    for code in ("view_salary_profiles", "manage_salary_profiles"):
        grant_operation(identity[1], "payroll." + code, scope="all")
    prep(user)
    services.materialize_calculated_close(user, month=MONTH)
    assert services.close_dashboard(user, month=MONTH)["state"] == "CALCULATED"

    profile = m.PayrollPersonProfile.objects.get(person=p)
    services.add_payroll_line_segment(
        user,
        p.pk,
        salary_line="FUNCTIONAL",
        effective_from=date(2026, 12, 15),
        expected_version=profile.version,
        reason="月中转职能线",
    )
    assert services.close_dashboard(user, month=MONTH)["state"] == "COLLECTING"
    assert services.locked_salary_snapshot(MONTH) is None

    # 再次试算通过后，同周期另一名已有封口考勤行的员工新建当月薪资档案，同样撤回 CALCULATED 草稿
    prep(user)
    assert services.close_dashboard(user, month=MONTH)["state"] == "CALCULATED"
    cycle = m.PayrollAttendanceCycle.objects.get(month=START)
    newcomer = Person.objects.create(
        name="晚建档员工",
        employee_no="MCE-LATE-PROF-01",
        employment_type="FULL_TIME",
        employment_status="EMPLOYED",
        company=identity[2],
        hire_date=START,
    )
    EmploymentAssignment.objects.create(
        person=newcomer,
        organization=identity[2],
        company=identity[2],
        employment_type="FULL_TIME",
        effective_from=START,
    )
    _attendance(
        newcomer,
        cycle,
        m=21,
        leave_annual_days=0,
        functional_source="RESIGNED_EXCEL_IMPORT",
        feishu_details_json={"annual_leave_observed": True},
    )
    services.create_payroll_profile(
        user,
        person_id=newcomer.pk,
        effective_from=START,
        payroll_entity_id=profile.payroll_entity_id,
        p_amount=D("5000.00"),
        salary_line="PROJECT",
        reason="补建当月薪资档案",
    )
    assert services.close_dashboard(user, month=MONTH)["state"] == "COLLECTING"


def test_initial_commission_confirm_withdraws_calculated_draft_and_refuses_locked_draft(
    prepared_case, identity, settings, monkeypatch
):
    from modules.payroll.use_cases import commission_workflow as cw

    user, p, _, _ = prepared_case
    for code in (
        "view_profit_commissions",
        "manage_profit_commissions",
        "confirm_profit_commissions",
    ):
        grant_operation(identity[1], "payroll." + code, scope="all")

    # 模拟提成试算快照已就绪，工资草稿在过渡配置下曾进入 CALCULATED
    prep(user)
    services.materialize_calculated_close(user, month=MONTH)
    assert services.close_dashboard(user, month=MONTH)["state"] == "CALCULATED"

    settings.PAYROLL_MONTHLY_SOURCE_RELEASES[MONTH].pop("performance", None)
    fake_snap = {
        "lines": [],
        "projects": [],
        "parents": [],
        "losses": [],
        "allocations": [],
        "results": [
            {
                "person_id": p.pk,
                "employee_no": p.employee_no,
                "name": p.name,
                "components": {"PA": "300.00"},
                "salary_columns": {"AH": "300.00", "AI": "0.00"},
                "manager_sample": None,
            }
        ],
        "issues": [],
        "claims": [],
        "pm_people": [],
        "subjects": {},
        "exact_rows": {},
        "role_evidence": [],
    }
    monkeypatch.setattr(cw, "_compute", lambda month, inputs: fake_snap)
    monkeypatch.setattr(cw.timezone, "localdate", lambda *a, **kw: date(2026, 12, 25))
    trial_out = services.commissions.trial(
        user, MONTH, expected_version=0, idempotency_key=str(uuid4())
    )
    assert trial_out["version"] == 1

    # 1. 若当月工资草稿已处于 LOCKED 归档态，禁止首次确认提成篡改已归档月份上游
    draft = m.MonthlyPayrollDraft.objects.get(cycle__month=START)
    draft.state = m.MonthlyPayrollDraft.State.LOCKED
    draft.save(update_fields=["state"])
    with pytest.raises(HttpError) as exc_locked:
        services.commissions.confirm(user, MONTH, expected_version=1, idempotency_key=str(uuid4()))
    assert exc_locked.value.status_code == 409

    # 2. 当月工资草稿处于未锁账 CALCULATED 态时，首次确认提成必须自动 touch_draft 撤回旧试算快照
    draft.state = m.MonthlyPayrollDraft.State.CALCULATED
    draft.save(update_fields=["state"])
    before_rev = draft.revision
    confirmed_out = services.commissions.confirm(
        user, MONTH, expected_version=1, idempotency_key=str(uuid4())
    )
    assert confirmed_out["status"] == "CONFIRMED"
    draft.refresh_from_db()
    assert draft.state == m.MonthlyPayrollDraft.State.COLLECTING
    assert draft.revision == before_rev + 1
    assert services.locked_salary_snapshot(MONTH) is None
