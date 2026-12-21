"""MMOS 2.17.0 飞书文档锁定项（第 2、3、5 项）端到端回归测试。

覆盖：
1. 第 5 项：M 月薪资默认扣 M 月五险一金与个税（offset=0），预留 0/1 偏移位与自助导入确认。
2. 第 3 项：月中换合同主体默认归入最新有效主体全月发放，跨主体同归属月代扣自动汇总，
   发薪底表只生成最新主体一条打款记录，报税底表按实际申报主体导出。
3. 第 2 项：取消人工锁账/反锁门禁；试算核对态不回写培训锁定，出具工资条或底表时固化快照与四联动，
   无反锁直接修改重算演进 V2（释放移除的培训锁定、仅对变动员工出更正版），飞书终审自动归档。
"""

import json
from datetime import date
from uuid import uuid4

import httpx
import pytest
from cryptography.fernet import Fernet
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation
from tests.test_monthly_salary_batch2 import MONTH, START, _source_fixture, payload
from tests.test_monthly_salary_trial import _attendance, _cycle, _employee, _grant
from tests.test_salary_closing import release

from modules.hr import services as hr
from modules.hr.models import Candidate, CandidateNumberReservation, EmploymentContract
from modules.integration import services as integration
from modules.integration.feishu.payroll_approval import read_payroll_terminal_approval
from modules.organization.models import CompanyCalendarDay, HolidayCalendarDataset
from modules.payroll import models as m
from modules.payroll import services
from modules.payroll.tests.test_statutory_import import chengdu, tax_file
from modules.payroll.use_cases.close_costs import approved_pay_facts
from modules.payroll.use_cases.payroll_identity import save_person_identity

pytest_plugins = ["tests.test_monthly_salary_trial"]
pytestmark = pytest.mark.django_db


def _setup_month_env(identity, settings):
    user, actor, company = identity
    _grant(identity)
    for code in (
        "manage_monthly_salary_adjustments",
        "manage_statutory_imports",
        "confirm_statutory_imports",
        "correct_statutory_tax",
        "prepare_monthly_salary",
        "lock_monthly_salary",
        "reopen_monthly_salary",
        "waive_monthly_income_tax",
        "view_payslips",
        "manage_payslips",
        "view_payslip_summary",
        "export_payslips",
        "export_salary_settlement",
    ):
        grant_operation(actor, "payroll." + code, scope="all")
    for key, lookup in [
        ("PAYROLL_IDENTITY", True),
        ("HR_BANK_ACCOUNT", True),
        ("PAYROLL_CLOSE", False),
    ]:
        setattr(settings, key + "_ENCRYPTION_KEYS", {"test": Fernet.generate_key().decode()})
        setattr(settings, key + "_ACTIVE_KEY", "test")
        if lookup:
            setattr(settings, key + "_LOOKUP_KEY", "synthetic-lookup-" + ("x" * 32))
    ds = HolidayCalendarDataset.objects.create(
        year=2026,
        digest="b" * 64,
        source_url="https://example.invalid/calendar-217",
        papers=[],
        days=[],
    )
    CompanyCalendarDay.objects.bulk_create(
        [
            CompanyCalendarDay(
                company=company,
                day=date(2026, 12, d),
                is_working_day=d <= 21,
                category="WEEKDAY" if d <= 21 else "WEEKEND",
                source="HOLIDAY_CN",
                dataset=ds,
                updated_by=user,
            )
            for d in range(1, 32)
        ]
    )
    settings.PAYROLL_FINAL_EXPORT_CONFIG = {
        "BANK": {
            "filename": "bank-{month}-v{version}.xlsx",
            "sheet": "发薪明细",
            "columns": [
                {"header": "工号", "source": "employee_no"},
                {"header": "姓名", "source": "name"},
                {"header": "主体", "source": "F"},
                {"header": "实发", "source": "BB"},
                {"header": "卡号", "source": "bank_number"},
            ],
        },
        "TAX": {
            "filename": "tax-{month}-v{version}.xlsx",
            "sheet": "报税明细",
            "columns": [
                {"header": "工号", "source": "employee_no"},
                {"header": "姓名", "source": "name"},
                {"header": "主体", "source": "F"},
                {"header": "个税", "source": "AV"},
                {"header": "证件号", "source": "id_number"},
            ],
        },
    }
    cycle = _cycle()
    return user, actor, company, cycle


def _upload(user, *, entity_id, source, salary_month=MONTH, fee_month=MONTH, **extra):
    return services.stage_statutory_batch(
        user,
        salary_month=salary_month,
        fee_month=fee_month,
        entity_id=entity_id,
        files=[SimpleUploadedFile(source.filename, source.content)],
        idempotency_key=str(uuid4()),
        **extra,
    )


def _confirm(user, staged, **extra):
    return services.confirm_statutory_batch(
        user,
        staged["id"],
        expected_version=staged["version"],
        idempotency_key=str(uuid4()),
        **extra,
    )


def test_item5_same_month_default_offset_reserve_and_self_service_import(identity, settings):
    user, _, company, cycle = _setup_month_env(identity, settings)
    settings.PAYROLL_STATUTORY_IMPORT_CONFIG = {}
    settings.PAYROLL_CLOSE_CONFIG = {}
    assert settings.PAYROLL_DEDUCTION_MONTH_OFFSET == 0

    p, v = _employee(company, no="MCE-ITEM5-01")
    _attendance(
        p,
        cycle,
        m=21,
        leave_annual_days=0,
        functional_source="RESIGNED_EXCEL_IMPORT",
        feishu_details_json={"annual_leave_observed": True},
    )
    _source_fixture(settings, p.pk)
    doc = "PASS550001"
    save_person_identity(person_id=p.pk, id_number=doc, actor=user)
    services.save_monthly_adjustment(user, p.pk, **payload())

    tax_src = tax_file("B1", rows=[(p.name, doc, "36.80")], entity=v.payroll_entity_id)
    fund_src = chengdu(
        month=MONTH,
        name=p.name,
        doc=doc,
        status="正常",
        amounts=("180.00", "180.00", "360.00"),
    )

    # 默认 M=M（offset=0）下，上传 M+1（2027-01）会被拦截；切到偏移=1 时 M+1 可放行。
    m_plus_one = _upload(user, entity_id=v.payroll_entity_id, source=tax_src, fee_month="2027-01")
    assert not m_plus_one["can_confirm"]
    assert "fee_month_mapping_unconfirmed" in m_plus_one["issues"]

    settings.PAYROLL_DEDUCTION_MONTH_OFFSET = 1
    m_plus_one_allowed = _upload(
        user, entity_id=v.payroll_entity_id, source=tax_src, fee_month="2027-01"
    )
    assert m_plus_one_allowed["can_confirm"], m_plus_one_allowed["issues"]

    # 恢复默认 offset=0（M 月薪资扣 M 月五险一金与个税），免 SHA 清单直接自助导入确认。
    settings.PAYROLL_DEDUCTION_MONTH_OFFSET = 0
    staged_tax = _upload(user, entity_id=v.payroll_entity_id, source=tax_src, fee_month=MONTH)
    assert staged_tax["can_confirm"], staged_tax["issues"]
    assert _confirm(user, staged_tax)["status"] == "CONFIRMED"

    staged_fund = _upload(user, entity_id=v.payroll_entity_id, source=fund_src, fee_month=MONTH)
    assert staged_fund["can_confirm"], staged_fund["issues"]
    assert _confirm(user, staged_fund)["status"] == "CONFIRMED"

    trial_row = services.monthly_salary_trial(user, month=MONTH)["items"][0]
    assert trial_row["columns"]["AV"] == "36.80"
    assert trial_row["columns"]["AZ"] == "180.00"


def test_item3_mid_month_switch_consolidates_latest_entity_and_aggregates_cross_entity_deductions(
    identity, settings
):
    user, _, company, cycle = _setup_month_env(identity, settings)
    settings.PAYROLL_STATUTORY_IMPORT_CONFIG = {}
    settings.PAYROLL_CLOSE_CONFIG = {}

    muchen = m.PayrollEntity.objects.create(code="cq-muchen", name="重庆沐晨")
    chengchen = m.PayrollEntity.objects.create(code="cq-chengchen", name="重庆橙晨")
    third_entity = m.PayrollEntity.objects.create(code="cq-third", name="重庆第三主体")

    p, v1 = _employee(company, no="MCE-ITEM3-01")
    v1.payroll_entity = muchen
    v1.payroll_entity_name_snapshot = muchen.name
    v1.effective_from = START
    v1.effective_to = date(2026, 12, 10)
    v1.save(
        update_fields=[
            "payroll_entity",
            "payroll_entity_name_snapshot",
            "effective_from",
            "effective_to",
        ]
    )
    v2 = m.PayrollProfileVersion.objects.create(
        profile=v1.profile,
        payroll_entity=chengchen,
        payroll_entity_name_snapshot=chengchen.name,
        version_no=2,
        effective_from=date(2026, 12, 11),
        change_type="TRANSFER",
        tax_type="WAGES_SALARIES",
        salary_line="PROJECT",
        p_amount=v1.p_amount,
        a_amount=v1.a_amount,
        m_amount=v1.m_amount,
        p_unit=v1.p_unit,
    )

    _attendance(
        p,
        cycle,
        m=21,
        leave_annual_days=0,
        functional_source="RESIGNED_EXCEL_IMPORT",
        feishu_details_json={"annual_leave_observed": True},
    )
    _source_fixture(settings, p.pk)
    doc = "PASS330001"
    save_person_identity(person_id=p.pk, id_number=doc, actor=user)
    hr.switch_person_payroll_bank_card(
        p.pk, bank_name="合成银行", branch_name="重庆支行", account_number="6222000000000331"
    )
    release(settings, "training", {"rows": {str(p.pk): {"AO": "0.00", "payable_ids": []}}})
    release(
        settings,
        "insurance",
        {
            "rows": {str(p.pk): {"AW": "20", "AX": "5", "AY": "1", "employer_social": "65"}},
            "fee_month": MONTH,
            "mapping_ref": "approved-M",
        },
    )
    services.save_monthly_adjustment(user, p.pk, **payload())

    # 校验 F 列优先级：HR 月内新签有效主合同晚于档案版本时取合同主体；同日或更晚档案版本优先。
    contract = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "person_id": p.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "state": "signed",
            "signed_at": "2026-12-15T10:00:00+08:00",
            "signing_company": third_entity.name,
            "terms": {"starts_on": "2026-12-15"},
        },
    )
    trial_contract_override = services.monthly_salary_trial(user, month=MONTH)["items"][0]
    assert trial_contract_override["columns"]["F"] == third_entity.name
    assert not any("月中换主体" in msg for msg in trial_contract_override["issues"])

    # 移除该额外测试合同，恢复真实场景：沐晨（12-01..12-10）-> 橙晨（12-11..12-31）。
    contract.delete()
    third_entity.delete()
    assert v2.payroll_entity_id == chengchen.pk

    # 原主体沐晨与新主体橙晨均在 PAYROLL_STATUTORY_IMPORT_CONFIG={} 下自助导入当月公积金与个税。
    muchen_fund = chengdu(
        month=MONTH, name=p.name, doc=doc, status="正常", amounts=("120.00", "120.00", "240.00")
    )
    muchen_tax = tax_file("B1", rows=[(p.name, doc, "20.00")], entity=muchen.pk)
    assert (
        _confirm(user, _upload(user, entity_id=muchen.pk, source=muchen_fund))["status"]
        == "CONFIRMED"
    )
    assert (
        _confirm(user, _upload(user, entity_id=muchen.pk, source=muchen_tax))["status"]
        == "CONFIRMED"
    )

    # 同主体沐晨重复上传第二份同月扣款仍必须被拦截防重。
    dup_muchen_tax = _upload(
        user,
        entity_id=muchen.pk,
        source=tax_file("B1", rows=[(p.name, doc, "21.00")], entity=muchen.pk),
    )
    assert not dup_muchen_tax["can_confirm"]
    assert "deduction_already_confirmed" in dup_muchen_tax["issues"]

    # 新主体橙晨导入同月公积金（180.00）与个税（50.00），应与沐晨自动汇总，不报错、不漏扣。
    chengchen_fund = chengdu(
        month=MONTH, name=p.name, doc=doc, status="正常", amounts=("180.00", "180.00", "360.00")
    )
    chengchen_tax = tax_file("B1", rows=[(p.name, doc, "50.00")], entity=chengchen.pk)
    assert (
        _confirm(user, _upload(user, entity_id=chengchen.pk, source=chengchen_fund))["status"]
        == "CONFIRMED"
    )
    assert (
        _confirm(user, _upload(user, entity_id=chengchen.pk, source=chengchen_tax))["status"]
        == "CONFIRMED"
    )

    row = services.monthly_salary_trial(user, month=MONTH)["items"][0]
    assert row["columns"]["F"] == "重庆橙晨"
    assert row["columns"]["AV"] == "70.00"
    assert row["columns"]["AZ"] == "300.00"
    assert not row["issues"]

    recon = services.monthly_salary_reconciliation(user, month=MONTH)
    assert recon["state"] == "BALANCED" and recon["company"]["difference"] == "0.00"
    assert [(e["entity_id"], e["name"]) for e in recon["entities"]] == [(chengchen.pk, "重庆橙晨")]

    # 试算核对后生成快照：发薪底表只生成橙晨 1 条打款记录；报税底表按实际申报主体导出。
    dash = services.close_dashboard(user, month=MONTH)
    services.prepare_salary(
        user, month=MONTH, expected_revision=dash["revision"], idempotency_key=uuid4()
    )
    close_id = services.materialize_calculated_close(user, month=MONTH)
    snap = services.locked_salary_snapshot(MONTH)
    assert snap["id"] == close_id and len(snap["rows"]) == 1
    frozen_row = snap["rows"][0]
    assert frozen_row["entity_id"] == chengchen.pk
    assert frozen_row["columns"]["F"] == "重庆橙晨"
    bank_alloc = frozen_row["settlement_allocations"]["BANK"]
    tax_alloc = frozen_row["settlement_allocations"]["TAX"]
    assert len(bank_alloc) == 1
    assert bank_alloc[0]["entity_id"] == chengchen.pk
    assert bank_alloc[0]["columns"]["BB"] == frozen_row["columns"]["BB"]
    assert {item["entity_id"]: item["columns"]["AV"] for item in tax_alloc} == {
        muchen.pk: "20.00",
        chengchen.pk: "50.00",
    }


def test_item2_no_manual_lock_snapshot_evolution_four_linkages_and_feishu_auto_archive(
    identity, settings, monkeypatch
):
    user, _, company, cycle = _setup_month_env(identity, settings)
    settings.PAYROLL_STATUTORY_IMPORT_CONFIG = {}
    settings.PAYROLL_CLOSE_CONFIG = {}

    p1, v1 = _employee(company, no="MCE-ITEM2-01")
    p2, v2 = _employee(company, no="MCE-ITEM2-02")
    v2.payroll_entity = v1.payroll_entity
    v2.payroll_entity_name_snapshot = v1.payroll_entity.name
    v2.save(update_fields=["payroll_entity", "payroll_entity_name_snapshot"])

    from modules.payroll.tests.test_payslip_files import config as settlement_export_config

    # release() 会修改这个字典，不能把合成的应急提成记录带到后续测试。
    settings.PAYROLL_MONTHLY_SOURCE_RELEASES = {}
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.InMemoryStorage"}}
    settings.PAYROLL_FINAL_EXPORT_CONFIG = {
        kind: settlement_export_config(kind, "SHEETS") for kind in ("BANK", "TAX")
    }
    for idx, (person, doc, card_no) in enumerate(
        [(p1, "PASS220001", "6222000000000221"), (p2, "PASS220002", "6222000000000222")],
        start=1,
    ):
        _attendance(
            person,
            cycle,
            m=21,
            leave_annual_days=0,
            functional_source="RESIGNED_EXCEL_IMPORT",
            feishu_details_json={"annual_leave_observed": True},
        )
        save_person_identity(person_id=person.pk, id_number=doc, actor=user)
        hr.switch_person_payroll_bank_card(
            person.pk, bank_name="合成银行", branch_name=f"支行{idx}", account_number=card_no
        )
        services.save_monthly_adjustment(user, person.pk, **payload())

    benefit_row = {
        "AJ": "0",
        "AK": "0",
        "commute_eligible": False,
        "retention_eligible": False,
        "trainee_eligible": False,
        "special_details": [],
    }
    release(
        settings,
        "benefits",
        {"rows": {str(p1.pk): benefit_row, str(p2.pk): benefit_row}},
    )
    release(
        settings,
        "performance",
        {"rows": {str(p1.pk): {"AH": "0", "AI": "0"}, str(p2.pk): {"AH": "0", "AI": "0"}}},
    )

    candidate = Candidate.objects.create(
        source_key="synthetic-item2-candidate", details={"name": p1.name}
    )
    CandidateNumberReservation.objects.create(
        source_key=candidate.source_key, person=p1, employee_no=p1.employee_no, sequence=992
    )
    pay = m.TrainingSubsidyPayable.objects.create(
        candidate=candidate, basis="confirmed_exit", days=2, amount=160
    )
    release(
        settings,
        "training",
        {
            "rows": {
                str(p1.pk): {"AO": "160.00", "payable_ids": [pay.pk]},
                str(p2.pk): {"AO": "0.00", "payable_ids": []},
            }
        },
    )
    release(
        settings,
        "insurance",
        {
            "rows": {
                str(p1.pk): {"AW": "20", "AX": "5", "AY": "1", "employer_social": "65"},
                str(p2.pk): {"AW": "20", "AX": "5", "AY": "1", "employer_social": "65"},
            },
            "fee_month": MONTH,
            "mapping_ref": "approved-M",
        },
    )

    for person, doc in [(p1, "PASS220001"), (p2, "PASS220002")]:
        f_src = chengdu(
            month=MONTH,
            name=person.name,
            doc=doc,
            status="正常",
            amounts=("50.00", "50.00", "100.00"),
        )
        t_src = tax_file("B1", rows=[(person.name, doc, "12.00")], entity=v1.payroll_entity_id)
        assert (
            _confirm(user, _upload(user, entity_id=v1.payroll_entity_id, source=f_src))["status"]
            == "CONFIRMED"
        )
        assert (
            _confirm(user, _upload(user, entity_id=v1.payroll_entity_id, source=t_src))["status"]
            == "CONFIRMED"
        )

    # 1. 纯试算核对（prepare_salary）：绝不提前回写 TrainingSubsidyPayable.downstream_locked_at。
    from modules.payroll.use_cases.payroll_profiles import set_retention_subsidy_status

    set_retention_subsidy_status(person_id=p1.pk, active=True, effective_month=START, actor=user)
    rev0 = services.close_dashboard(user, month=MONTH)["revision"]
    services.prepare_salary(user, month=MONTH, expected_revision=rev0, idempotency_key=uuid4())
    pay.refresh_from_db()
    assert pay.downstream_locked_at is None
    period_state = services.payslips.period(user, MONTH)
    assert period_state["ready"] is True
    assert period_state["state"] == "CALCULATED"
    assert period_state["close_id"] is None and period_state["version"] == 1

    # 2. 不点人工「锁账」，直接生成工资条并导出底表，原子固化 V1 快照与四项联动。
    gen_v1 = services.payslips.generate(user, month=MONTH, idempotency_key=uuid4())
    assert gen_v1["count"] == 2
    period_v1 = services.payslips.period(user, MONTH)
    v1_close_id = period_v1["close_id"]
    assert v1_close_id is not None and period_v1["version"] == 1

    pay.refresh_from_db()
    assert pay.downstream_locked_at is not None
    v1_costs = approved_pay_facts([p1.pk, p2.pk], [START])
    assert v1_costs["status"] == "AVAILABLE"
    p1_v1_cost = v1_costs["monthly"][p1.pk, START]

    # 冻结发薪卡快照核验：切换实时发薪卡后，V1 导出仍使用冻结卡号。
    hr.switch_person_payroll_bank_card(
        p1.pk, bank_name="新卡银行", branch_name="新支行", account_number="6222000000009999"
    )
    frozen_ids = services.locked_export_identities(user, v1_close_id, [p1.pk])
    assert frozen_ids[p1.pk]["bank_number"] == "6222000000000221"

    bank_job = services.payslips.request_export(
        user, month=MONTH, kind="BANK", formal=True, idempotency_key=uuid4()
    )
    assert bank_job["close_id"] == v1_close_id
    services.payslips.render_job(bank_job["id"])
    assert services.payslips.status(user, bank_job["id"], formal=True)["state"] == "READY"

    # 资格更正必须立即停用本次试算及已准备的正式文件，不能等后续手工调整触发。
    set_retention_subsidy_status(
        person_id=p1.pk, active=False, clear_qualification=True, actor=user
    )
    assert services.close_dashboard(user, month=MONTH)["active_version"] is None
    with pytest.raises(HttpError) as blocked:
        services.payslips.download(user, bank_job["id"], formal=True)
    assert blocked.value.status_code == 409

    # 3. 不点任何人工「反锁」按钮，直接调整 p1 工资并移除 p1 的培训补贴，重算推进至 V2。
    p1_adj = m.MonthlySalaryAdjustment.objects.filter(person=p1).order_by("-version").first()
    services.save_monthly_adjustment(
        user,
        p1.pk,
        **payload(
            expected_version=p1_adj.version,
            amounts={
                "AM": "200.00",
                "AQ": "0",
                "AR": "50.00",
                "AS": "12.50",
                "AT": "-10.00",
            },
            arrears_formula="25 * 2",
            taxable_arrears_formula="25/2",
        ),
    )
    release(
        settings,
        "training",
        {
            "rows": {
                str(p1.pk): {"AO": "0.00", "payable_ids": []},
                str(p2.pk): {"AO": "0.00", "payable_ids": []},
            },
            "version": 10,
        },
    )
    # 修改期间旧版 V1 底表下载自动失效（防止下载过期文件），但 V1 仍保留在历史中。
    with pytest.raises(HttpError) as stale_err:
        services.payslips.download(user, bank_job["id"], formal=True)
    assert stale_err.value.status_code == 409

    rev1 = services.close_dashboard(user, month=MONTH)["revision"]
    services.prepare_salary(user, month=MONTH, expected_revision=rev1, idempotency_key=uuid4())
    gen_v2 = services.payslips.generate(user, month=MONTH, idempotency_key=uuid4())
    # 仅变动员工 p1 生成 V2 更正版工资条，未变动员工 p2 保持 V1。
    assert gen_v2["count"] == 1

    pay.refresh_from_db()
    assert pay.downstream_locked_at is None
    v2_costs = approved_pay_facts([p1.pk, p2.pk], [START])
    assert v2_costs["monthly"][p1.pk, START] != p1_v1_cost

    entries_v2 = {
        item["person_id"]: item for item in services.payslips.ledger(user, month=MONTH)["items"]
    }
    assert entries_v2[p1.pk]["version"] == 2
    assert entries_v2[p2.pk]["version"] == 1
    assert "as_difference" not in services.payslips.preview(user, entries_v2[p1.pk]["id"])
    assert services.payslips.reconcile(user, entries_v2[p1.pk]["id"])["as_difference"] == "12.5"

    # 4. 关联飞书审批单：未终审仅登记单号；终审 APPROVED 时自动归档为 LOCKED。
    dash_before_link = services.close_dashboard(user, month=MONTH)
    services.bind_salary_approval(
        user,
        month=MONTH,
        expected_revision=dash_before_link["revision"],
        approval_ref="FEISHU-PENDING-001",
        idempotency_key=uuid4(),
    )
    dash_pending = services.close_dashboard(user, month=MONTH)
    assert dash_pending["state"] == "CALCULATED"
    assert dash_pending["linked_approval_ref"] == "FEISHU-PENDING-001"
    assert dash_pending["history"] == dash_before_link["history"]
    for item in dash_pending["history"]:
        assert item["mode"] == "CALCULATED_SNAPSHOT"
        assert item["approval_ref"].startswith(f"CALC-{MONTH}-V{item['version']}-")

    settings.FEISHU_FINANCE_APP_ID = "synthetic-finance"
    settings.FEISHU_FINANCE_APP_SECRET = "test-only"
    settings.FEISHU_FINANCE_APPROVAL_TENANT_KEY = "test-tenant"
    settings.PAYROLL_CLOSE_CONFIG = {
        "lock_user_ids": [user.pk],
        "approval": {
            "application": "finance",
            "app_id": "synthetic-finance",
            "tenant_key": "test-tenant",
            "definition_code": "salary-approved",
            "correction_code": "correction-approved",
            "month_control": "month",
            "digest_control": "digest",
        },
    }

    def transport(req):
        if req.method == "POST":
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic-token"})
        ref = req.url.path.rsplit("/", 1)[-1]
        template = {
            "FEISHU-APPROVED-002": "salary-approved",
            "FEISHU-CORRECTION-003": "correction-approved",
        }[ref]
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "instance_code": ref,
                    "approval_code": template,
                    "status": "APPROVED",
                    "reverted": False,
                    "serial_number": "SIM-217",
                    "end_time": str(int(timezone.now().timestamp() * 1000)),
                    "form": json.dumps(
                        [
                            {"id": "month", "type": "input", "value": MONTH},
                            {"id": "digest", "type": "input", "value": dash_pending["digest"]},
                        ]
                    ),
                },
            },
        )

    monkeypatch.setattr(
        integration,
        "read_payroll_terminal_approval",
        lambda ref, **kwargs: read_payroll_terminal_approval(
            ref, **kwargs, transport=httpx.MockTransport(transport)
        ),
    )
    services.bind_salary_approval(
        user,
        month=MONTH,
        expected_revision=dash_pending["revision"],
        approval_ref="FEISHU-APPROVED-002",
        idempotency_key=uuid4(),
    )
    dash_archived = services.close_dashboard(user, month=MONTH)
    assert dash_archived["state"] == "LOCKED"
    assert dash_archived["active_version"] == 2
    assert [h["version"] for h in dash_archived["history"]] == [2, 1]
    approved, previous = dash_archived["history"]
    assert previous == dash_pending["history"][1]
    assert approved == {
        **dash_pending["history"][0],
        "mode": "ARCHIVED",
        "approval_ref": "FEISHU-APPROVED-002",
    }
    assert services.locked_salary_snapshot(MONTH)["approval_ref"] == approved["approval_ref"]
    original = m.PayrollCloseVersion.objects.get(pk=approved["id"])
    assert original.approval_ref == dash_pending["history"][0]["approval_ref"]
    assert original.approval_evidence["mode"] == "CALCULATED_SNAPSHOT"

    # 更正审批改变本月可编辑状态，保留旧版实际终审单号和未获批试算记录。
    services.reopen_salary_month(
        user,
        month=MONTH,
        expected_revision=dash_archived["revision"],
        version=2,
        reason="更正后重新核对",
        approval_ref="FEISHU-CORRECTION-003",
        idempotency_key=uuid4(),
    )
    reopened = services.close_dashboard(user, month=MONTH)
    assert reopened["state"] == "CALCULATED"
    assert reopened["history"] == dash_archived["history"]
    assert not reopened["linked_approval_ref"]
    services.prepare_salary(
        user, month=MONTH, expected_revision=reopened["revision"], idempotency_key=uuid4()
    )
    services.payslips.generate(user, month=MONTH, idempotency_key=uuid4())
    new = services.close_dashboard(user, month=MONTH)
    assert new["history"][0]["approval_ref"].startswith(f"CALC-{MONTH}-V3-")
    assert new["history"][1:] == dash_archived["history"]
    assert not new["linked_approval_ref"]
