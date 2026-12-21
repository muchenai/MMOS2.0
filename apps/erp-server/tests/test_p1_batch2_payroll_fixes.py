"""存量核心 P1 第 2 批（社保、提成与稳岗 S01-S04 / S09-S12 / S14）定向回归测试。"""

from __future__ import annotations

import io
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from ninja.errors import HttpError
from openpyxl import Workbook
from tests.test_payroll_phase1_loop4 import MINIMAL_PNG, VALID_ID_1, _build_xlsx
from tests.test_payroll_phase1_loop4 import identity_keys as identity_keys
from tests.test_payroll_phase1_loop4 import loop4_env as loop4_env

from modules.hr.models import EmploymentAssignment, Person, PersonnelChange, Resignation
from modules.iam.models import BusinessPermissionCutover
from modules.organization.models import Organization
from modules.payroll import services as payroll_services
from modules.payroll.models import (
    PayrollAttendanceCycle,
    PayrollAttendanceFusionRow,
    PayrollEntity,
    PayrollPersonProfile,
    PayrollProfileVersion,
    PayrollRetentionTenure,
    PayrollSocialChangeTask,
    PayrollSocialSecurityProfile,
)
from modules.payroll.use_cases.payroll_identity import save_person_identity

pytestmark = pytest.mark.django_db
SHANGHAI = ZoneInfo("Asia/Shanghai")


def _make_sheets_xlsx(sheets: dict[str, list[list[object]]]) -> bytes:
    wb = Workbook()
    first = True
    for name, rows in sheets.items():
        ws = wb.active if first else wb.create_sheet(title=name)
        ws.title = name
        first = False
        for row in rows:
            ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_admin_and_company(suffix: str):
    User = get_user_model()
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    company, _ = Organization.objects.get_or_create(
        organization_code=f"MC-B2-{suffix}",
        defaults={
            "organization_name": f"沐晨第2批测试公司{suffix}",
            "organization_type": "COMPANY",
            "status": "ACTIVE",
        },
    )
    entity, _ = PayrollEntity.objects.get_or_create(
        code=f"B2_ENT_{suffix}",
        defaults={
            "name": f"主体{suffix}",
            "taxpayer_id": f"91500000B2{suffix}",
            "is_enabled": True,
        },
    )
    admin = User.objects.create_user(username=f"b2_admin_{suffix}", password="x", is_superuser=True)
    return admin, company, entity


def test_s01_stale_queued_add_task_cannot_reinstate_resigned_stopped_person(loop4_env):
    """[S01] 11 月已增员、离职并停保后，原已排队的 12 月增员单不可把档案回写为在保。"""
    mgr = loop4_env["manager"]
    ent = loop4_env["entity_cq"]
    emp = Person.objects.create(
        employee_no="MCE-S01-01",
        name="停保防回写员工",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        employment_type="FULL_TIME",
        hire_date=date(2026, 11, 5),
    )

    # 先同步 11 月增员，再模拟同时存在已排队的 12 月增员单（提交前与提交后两种场景均须拦截）
    payroll_services.sync_social_change_tasks(mgr, month="2026-11")
    add_nov = PayrollSocialChangeTask.objects.get(
        person=emp, month=date(2026, 11, 1), task_type="ADD"
    )
    add_dec = PayrollSocialChangeTask.objects.create(
        person=emp,
        profile=add_nov.profile,
        payroll_entity=ent,
        month=date(2026, 12, 1),
        task_type=PayrollSocialChangeTask.TaskType.ADD,
        batch_round=PayrollSocialChangeTask.BatchRound.FIRST_HALF,
        status=PayrollSocialChangeTask.Status.SUBMITTED,
        trigger_source=PayrollSocialChangeTask.TriggerSource.ONBOARDING,
        trigger_date=date(2026, 11, 5),
        effective_month=date(2026, 12, 1),
    )
    add_jan_pending = PayrollSocialChangeTask.objects.create(
        person=emp,
        profile=add_nov.profile,
        payroll_entity=ent,
        month=date(2027, 1, 1),
        task_type=PayrollSocialChangeTask.TaskType.ADD,
        batch_round=PayrollSocialChangeTask.BatchRound.FIRST_HALF,
        status=PayrollSocialChangeTask.Status.PENDING,
        trigger_source=PayrollSocialChangeTask.TriggerSource.ONBOARDING,
        trigger_date=date(2026, 11, 5),
        effective_month=date(2027, 1, 1),
    )

    # 11 月增员办结 -> 离职 -> 11 月减员办结
    sub_nov = payroll_services.submit_social_change_task(
        mgr, task_id=add_nov.pk, version=add_nov.version
    )
    payroll_services.complete_social_change_task(
        mgr,
        task_id=add_nov.pk,
        version=sub_nov["version"],
        upload=SimpleUploadedFile("nov-add.png", MINIMAL_PNG, content_type="image/png"),
        effective_month="2026-11",
    )
    emp.employment_status = Person.EmploymentStatus.LEFT
    emp.save(update_fields=["employment_status"])
    Resignation.objects.create(person=emp, last_working_date=date(2026, 11, 20), status="APPROVED")
    payroll_services.sync_social_change_tasks(mgr, month="2026-11")
    rem_nov = PayrollSocialChangeTask.objects.get(
        person=emp, month=date(2026, 11, 1), task_type="REMOVE"
    )
    sub_rem = payroll_services.submit_social_change_task(
        mgr, task_id=rem_nov.pk, version=rem_nov.version
    )
    payroll_services.complete_social_change_task(
        mgr,
        task_id=rem_nov.pk,
        version=sub_rem["version"],
        upload=SimpleUploadedFile("nov-rem.png", MINIMAL_PNG, content_type="image/png"),
        effective_month="2026-11",
    )

    # 尝试办结已排队的 12 月增员单或提交 1 月增员单 -> 全部 409 拦截，档案维持停保与 11 月停保月
    with pytest.raises(HttpError) as comp_exc:
        payroll_services.complete_social_change_task(
            mgr,
            task_id=add_dec.pk,
            version=add_dec.version,
            upload=SimpleUploadedFile("dec-add.png", MINIMAL_PNG, content_type="image/png"),
            effective_month="2026-12",
        )
    assert comp_exc.value.status_code == 409

    with pytest.raises(HttpError) as sub_exc:
        payroll_services.submit_social_change_task(
            mgr, task_id=add_jan_pending.pk, version=add_jan_pending.version
        )
    assert sub_exc.value.status_code == 409

    prof = PayrollSocialSecurityProfile.objects.get(person=emp)
    assert prof.status == PayrollSocialSecurityProfile.Status.STOPPED
    assert prof.stop_month == date(2026, 11, 1)


def test_s02_failed_add_task_blocks_manual_profile_insured_override(loop4_env):
    """[S02] 增员任务标记失败后，不得通过改档直接置为在保绕过回执；首次历史建档仍可用。"""
    mgr = loop4_env["manager"]
    ent = loop4_env["entity_cq"]
    emp = loop4_env["emp_a"]

    payroll_services.sync_social_change_tasks(mgr, month="2026-11")
    task = PayrollSocialChangeTask.objects.get(person=emp, month=date(2026, 11, 1), task_type="ADD")
    payroll_services.fail_social_change_task(
        mgr, task_id=task.pk, version=task.version, failure_reason="社保网报校验驳回"
    )
    prof = PayrollSocialSecurityProfile.objects.get(person=emp)
    assert prof.status == PayrollSocialSecurityProfile.Status.EXCEPTION

    with pytest.raises(HttpError) as exc:
        payroll_services.upsert_social_security_profile(
            mgr,
            person_id=emp.pk,
            payroll_entity_id=ent.pk,
            city="重庆",
            contribution_base=Decimal("5000.00"),
            status=PayrollSocialSecurityProfile.Status.INSURED,
            version=prof.version,
        )
    assert exc.value.status_code == 409

    # 历史首次无任务人员仍可直接建档为在保
    hist = Person.objects.create(
        employee_no="MCE-S02-HIST",
        name="历史在保建档员",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        employment_type="FULL_TIME",
        hire_date=date(2025, 1, 1),
    )
    saved = payroll_services.upsert_social_security_profile(
        mgr,
        person_id=hist.pk,
        payroll_entity_id=ent.pk,
        city="重庆",
        contribution_base=Decimal("5000.00"),
        status=PayrollSocialSecurityProfile.Status.INSURED,
        start_month="2025-01",
    )
    assert saved["status"] == PayrollSocialSecurityProfile.Status.INSURED


def test_s03_rescanning_old_resignation_month_does_not_flag_rehired_person_for_remove(loop4_env):
    """[S03] 10 月离职、11 月复聘并登记在保后，重扫 10 月不得对新任职段生成减员待办。"""
    mgr = loop4_env["manager"]
    ent = loop4_env["entity_cq"]
    emp = Person.objects.create(
        employee_no="MCE-S03-01",
        name="复聘防误减员员工",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        employment_type="FULL_TIME",
        hire_date=date(2026, 11, 5),
    )
    Resignation.objects.create(person=emp, last_working_date=date(2026, 10, 20), status="APPROVED")
    prof = PayrollSocialSecurityProfile.objects.create(
        person=emp,
        payroll_entity=ent,
        city="重庆",
        start_month=date(2026, 11, 1),
        contribution_base=Decimal("5000.00"),
        status=PayrollSocialSecurityProfile.Status.INSURED,
    )

    res = payroll_services.sync_social_change_tasks(mgr, month="2026-10")
    assert res["remove_created"] == 0
    assert not PayrollSocialChangeTask.objects.filter(
        person=emp, month=date(2026, 10, 1), task_type="REMOVE"
    ).exists()
    prof.refresh_from_db()
    assert prof.status == PayrollSocialSecurityProfile.Status.INSURED


def test_s04_future_entity_transfer_does_not_trigger_current_month_social_task(loop4_env):
    """[S04] 次月才生效的转主体薪资版本，不得在本月同步时提前生成本月转主体社保任务。"""
    mgr = loop4_env["manager"]
    ent_a = loop4_env["entity_cq"]
    ent_b = loop4_env["entity_cc"]
    emp = Person.objects.create(
        employee_no="MCE-S04-01",
        name="未来转主体员工",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
        employment_type="FULL_TIME",
        hire_date=date(2026, 9, 1),
    )
    sal_prof = PayrollPersonProfile.objects.create(
        person=emp, payroll_entity=ent_b, salary_line="PROJECT"
    )
    PayrollProfileVersion.objects.create(
        profile=sal_prof,
        version_no=1,
        effective_from=date(2026, 9, 1),
        effective_to=date(2026, 12, 31),
        payroll_entity=ent_a,
        payroll_entity_name_snapshot=ent_a.name,
        salary_line="PROJECT",
        change_type="INITIAL",
        status="EFFECTIVE",
        p_amount=Decimal("6000.00"),
    )
    PayrollProfileVersion.objects.create(
        profile=sal_prof,
        version_no=2,
        effective_from=date(2027, 1, 1),
        payroll_entity=ent_b,
        payroll_entity_name_snapshot=ent_b.name,
        salary_line="PROJECT",
        change_type="TRANSFER",
        status="EFFECTIVE",
        p_amount=Decimal("6000.00"),
    )
    social_prof = PayrollSocialSecurityProfile.objects.create(
        person=emp,
        payroll_entity=ent_a,
        city="重庆",
        start_month=date(2026, 9, 1),
        contribution_base=Decimal("5000.00"),
        status=PayrollSocialSecurityProfile.Status.INSURED,
    )

    dec_sync = payroll_services.sync_social_change_tasks(mgr, month="2026-12")
    assert dec_sync["entity_transfer_created"] == 0
    assert not PayrollSocialChangeTask.objects.filter(
        person=emp, month=date(2026, 12, 1), task_type="ENTITY_TRANSFER"
    ).exists()

    # 若强行构造 12 月转乙公司任务，提交/办结同样校验生效月并 409 阻断
    premature_task = PayrollSocialChangeTask.objects.create(
        person=emp,
        profile=social_prof,
        payroll_entity=ent_b,
        month=date(2026, 12, 1),
        task_type=PayrollSocialChangeTask.TaskType.ENTITY_TRANSFER,
        batch_round=PayrollSocialChangeTask.BatchRound.FIRST_HALF,
        status=PayrollSocialChangeTask.Status.PENDING,
        trigger_source=PayrollSocialChangeTask.TriggerSource.ENTITY_CHANGE,
        trigger_date=date(2026, 12, 1),
        effective_month=date(2026, 12, 1),
    )
    with pytest.raises(HttpError) as exc:
        payroll_services.submit_social_change_task(
            mgr, task_id=premature_task.pk, version=premature_task.version
        )
    assert exc.value.status_code == 409

    # 到次年 1 月同步时应正常生成转入乙公司任务
    jan_sync = payroll_services.sync_social_change_tasks(mgr, month="2027-01")
    assert jan_sync["entity_transfer_created"] == 1
    assert PayrollSocialChangeTask.objects.filter(
        person=emp, month=date(2027, 1, 1), task_type="ENTITY_TRANSFER", payroll_entity=ent_b
    ).exists()


def test_s09_commission_rejects_malformed_commas_and_accepts_valid_thousands():
    """[S09] 提成金额中的非法逗号（如 12,34）必须阻断，合法千分位（1,234.50）正常解析。"""
    admin, company, _ = _make_admin_and_company("S09")
    emp = Person.objects.create(
        employee_no="MCE-S09-01",
        name="提成逗号校验员",
        person_type="INTERNAL",
        company=company,
        employment_type="FULL_TIME",
        employment_status="EMPLOYED",
    )

    bad_book = _make_sheets_xlsx(
        {
            "汇总": [
                ["员工编号", "姓名", "人员类别", "财务实得提成", "备注"],
                [emp.employee_no, emp.name, "经理", "12,34", "非法逗号"],
            ]
        }
    )
    bad_preview = payroll_services.preview_commission_import(
        admin, month="2026-11", filename="bad-comma.xlsx", raw_bytes=bad_book
    )
    assert bad_preview["can_confirm"] is False
    assert bad_preview["error_count"] == 1
    with pytest.raises(HttpError) as exc:
        payroll_services.confirm_commission_import(
            admin, month="2026-11", filename="bad-comma.xlsx", raw_bytes=bad_book
        )
    assert exc.value.status_code == 422

    ok_book = _make_sheets_xlsx(
        {
            "汇总": [
                ["员工编号", "姓名", "人员类别", "财务实得提成", "备注"],
                [emp.employee_no, emp.name, "经理", "¥1,234.50", "合法千分位"],
            ]
        }
    )
    ok_preview = payroll_services.preview_commission_import(
        admin, month="2026-11", filename="ok-comma.xlsx", raw_bytes=ok_book
    )
    assert ok_preview["can_confirm"] is True
    assert ok_preview["total_commission"] == "1234.50"


def test_s10_social_payment_import_rejects_malformed_commas_and_accepts_valid_thousands(loop4_env):
    """[S10] 重庆/成都五险实缴导入必须拒绝 4,00 等非法逗号金额，合法千分位正常入库。"""
    mgr = loop4_env["manager"]
    ent = loop4_env["entity_cq"]
    emp = loop4_env["emp_a"]

    bad_cd = _build_xlsx(
        [
            ["姓名", "证件类型", "证件号码", "缴费工资", "缴费基数", "费率", "应缴费额"],
            [emp.name, "居民身份证", VALID_ID_1, 5000, 5000, "8%", "4,00"],
        ]
    )
    bad_preview = payroll_services.preview_social_payment_import(
        mgr,
        payroll_entity_id=ent.pk,
        default_month="2026-11",
        files=[("2026-11——养老（个人）.xlsx", bad_cd)],
    )
    assert bad_preview["can_confirm"] is False
    assert bad_preview["error_count"] >= 1

    ok_cd = _build_xlsx(
        [
            ["姓名", "证件类型", "证件号码", "缴费工资", "缴费基数", "费率", "应缴费额"],
            [emp.name, "居民身份证", VALID_ID_1, "5,000.00", "5,000.00", "8%", "1,200.50"],
        ]
    )
    ok_preview = payroll_services.preview_social_payment_import(
        mgr,
        payroll_entity_id=ent.pk,
        default_month="2026-11",
        files=[("2026-11——养老（个人）.xlsx", ok_cd)],
    )
    assert ok_preview["can_confirm"] is True
    assert ok_preview["error_count"] == 0


def test_s11_and_s12_retention_opening_days_guards_format_precision_and_hire_date():
    """[S11/S12] 稳岗期初导入拦截非法逗号（5,0）、超精度小数以及早于入职日期的截止月。"""
    admin, company, entity = _make_admin_and_company("S1112")
    intern = Person.objects.create(
        employee_no="MCE-S11-01",
        name="稳岗期初校验实习生",
        person_type="INTERNAL",
        company=company,
        employment_type="INTERN",
        employment_status="EMPLOYED",
        hire_date=date(2026, 9, 1),
    )
    EmploymentAssignment.objects.create(
        person=intern,
        organization=company,
        company=company,
        employment_type="INTERN",
        effective_from=date(2026, 9, 1),
    )
    payroll_services.create_payroll_profile(
        admin,
        person_id=intern.pk,
        payroll_entity_id=entity.pk,
        salary_line="PROJECT",
        p_amount=Decimal("100.00"),
        p_unit="DAILY",
        effective_from=date(2026, 9, 1),
    )

    # S11: 非法逗号 5,0 与超过 4 位小数均阻断
    bad_comma = _make_sheets_xlsx(
        {
            "Sheet1": [
                ["员工编号", "姓名", "期初累计出勤天数"],
                [intern.employee_no, intern.name, "5,0"],
            ]
        }
    )
    res_comma = payroll_services.import_retention_opening_days(
        admin, cutoff_month="2026-09", filename="bad-comma.xlsx", raw_bytes=bad_comma
    )
    assert res_comma["status"] == "BLOCKED_ERRORS"
    assert res_comma["imported_count"] == 0

    bad_prec = _make_sheets_xlsx(
        {
            "Sheet1": [
                ["员工编号", "姓名", "期初累计出勤天数"],
                [intern.employee_no, intern.name, "50.12345"],
            ]
        }
    )
    res_prec = payroll_services.import_retention_opening_days(
        admin, cutoff_month="2026-09", filename="bad-prec.xlsx", raw_bytes=bad_prec
    )
    assert res_prec["status"] == "BLOCKED_ERRORS"

    # S12: 9 月入职，导入截至 8 月的 50 天必须阻断，不可计入本次任职
    pre_hire = _make_sheets_xlsx(
        {
            "Sheet1": [
                ["员工编号", "姓名", "期初累计出勤天数"],
                [intern.employee_no, intern.name, "50"],
            ]
        }
    )
    res_pre = payroll_services.import_retention_opening_days(
        admin, cutoff_month="2026-08", filename="pre-hire.xlsx", raw_bytes=pre_hire
    )
    assert res_pre["status"] == "BLOCKED_ERRORS"
    assert res_pre["imported_count"] == 0
    assert not PayrollRetentionTenure.objects.filter(person=intern).exists()

    # 对照：截至 9 月且格式合法可正常导入
    ok_book = _make_sheets_xlsx(
        {
            "Sheet1": [
                ["员工编号", "姓名", "期初累计出勤天数"],
                [intern.employee_no, intern.name, "50.25"],
            ]
        }
    )
    res_ok = payroll_services.import_retention_opening_days(
        admin, cutoff_month="2026-09", filename="ok.xlsx", raw_bytes=ok_book
    )
    assert res_ok["status"] == "SUCCEEDED"
    assert res_ok["imported_count"] == 1


def test_s14_prior_tenure_conversion_does_not_disrupt_rehired_intern_retention_accumulation(
    identity_keys,
):
    """[S14] 上段任职的 6 月转正记录不得干扰 9 月复聘日薪实习生的累计天数与 50 天达标。"""
    admin, company, entity = _make_admin_and_company("S14")
    intern = Person.objects.create(
        employee_no="MCE-S14-01",
        name="复聘稳岗实习生",
        person_type="INTERNAL",
        company=company,
        employment_type="INTERN",
        employment_status="EMPLOYED",
        hire_date=date(2026, 9, 1),
    )
    EmploymentAssignment.objects.create(
        person=intern,
        organization=company,
        company=company,
        employment_type="INTERN",
        effective_from=date(2026, 9, 1),
    )
    # 模拟上段任职（2026-06 转正为月薪 + 2026-07 离职），随后 2026-09 复聘为日薪实习生
    PersonnelChange.objects.create(
        person=intern,
        change_type="PROBATION_CONVERSION",
        status="APPLIED",
        effective_at=datetime(2026, 6, 15, 10, 0, tzinfo=SHANGHAI),
    )
    PersonnelChange.objects.create(
        person=intern,
        change_type="RESIGNATION",
        status="APPLIED",
        effective_at=datetime(2026, 7, 15, 10, 0, tzinfo=SHANGHAI),
    )
    profile = PayrollPersonProfile.objects.create(
        person=intern,
        payroll_entity=entity,
        salary_line="PROJECT",
        tax_type="INTERN_STIPEND",
    )
    PayrollProfileVersion.objects.create(
        profile=profile,
        version_no=1,
        effective_from=date(2026, 6, 15),
        effective_to=date(2026, 8, 31),
        payroll_entity=entity,
        payroll_entity_name_snapshot=entity.name,
        salary_line="PROJECT",
        change_type=PayrollProfileVersion.ChangeType.CONVERSION,
        status=PayrollProfileVersion.Status.EFFECTIVE,
        p_amount=Decimal("6000.00"),
        p_unit=PayrollProfileVersion.PayUnit.MONTHLY,
    )
    PayrollProfileVersion.objects.create(
        profile=profile,
        version_no=2,
        effective_from=date(2026, 9, 1),
        payroll_entity=entity,
        payroll_entity_name_snapshot=entity.name,
        salary_line="PROJECT",
        change_type=PayrollProfileVersion.ChangeType.INITIAL,
        status=PayrollProfileVersion.Status.EFFECTIVE,
        p_amount=Decimal("100.00"),
        p_unit=PayrollProfileVersion.PayUnit.DAILY,
    )
    save_person_identity(person_id=intern.pk, id_number="500103199901011234", actor=admin)

    months_and_days = (
        (date(2026, 9, 1), Decimal("30.0000")),
        (date(2026, 10, 1), Decimal("25.0000")),
    )
    for m, days in months_and_days:
        cyc = PayrollAttendanceCycle.objects.create(
            month=m, status=PayrollAttendanceCycle.Status.SEALED
        )
        PayrollAttendanceFusionRow.objects.create(
            cycle=cyc,
            person=intern,
            employee_no=intern.employee_no,
            person_name=intern.name,
            salary_line="PROJECT",
            total_attendance_days=days,
        )
        payroll_services.sync_retention_month(admin, month=m.strftime("%Y-%m"))

    tenures = list(PayrollRetentionTenure.objects.filter(person=intern).order_by("tenure_seq"))
    assert len(tenures) == 1
    assert tenures[0].is_current is True
    assert tenures[0].cumulative_days == Decimal("55.0000")
    assert tenures[0].qualified_month == date(2026, 10, 1)
    assert tenures[0].effective_month == date(2026, 11, 1)
    profile.refresh_from_db()
    assert profile.retention_subsidy_active is True
    assert profile.retention_subsidy_effective_month == date(2026, 11, 1)

    # 对照：本次任职内（2026-11-05）真实转全职，11 月同步须正常取消稳岗
    PayrollProfileVersion.objects.create(
        profile=profile,
        version_no=3,
        effective_from=date(2026, 11, 5),
        payroll_entity=entity,
        payroll_entity_name_snapshot=entity.name,
        salary_line="PROJECT",
        change_type=PayrollProfileVersion.ChangeType.INTERN_RETENTION,
        status=PayrollProfileVersion.Status.EFFECTIVE,
        p_amount=Decimal("5500.00"),
        p_unit=PayrollProfileVersion.PayUnit.MONTHLY,
    )
    cyc_nov = PayrollAttendanceCycle.objects.create(
        month=date(2026, 11, 1), status=PayrollAttendanceCycle.Status.SEALED
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=cyc_nov,
        person=intern,
        employee_no=intern.employee_no,
        person_name=intern.name,
        salary_line="PROJECT",
        total_attendance_days=Decimal("10.0000"),
    )
    res_nov = payroll_services.sync_retention_month(admin, month="2026-11")
    assert res_nov["cancelled_conversion_count"] == 1
    tenures[0].refresh_from_db()
    assert tenures[0].status == PayrollRetentionTenure.Status.CANCELLED_CONVERSION
    assert tenures[0].terminated_month == date(2026, 11, 1)
