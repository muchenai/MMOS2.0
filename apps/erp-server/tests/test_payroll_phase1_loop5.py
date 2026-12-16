"""MMOS 2.16.0 薪资体系一期 · 闭环五（提成导入、PM 历史亏损与 Offer 保底就高）测试。"""

from __future__ import annotations

import io
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from ninja.errors import HttpError
from openpyxl import Workbook
from tests.granular_helpers import grant_operation

from modules.audit.models import BusinessOperation
from modules.hr.models import EmploymentAssignment, Person, Resignation
from modules.iam.models import (
    BusinessPermissionCutover,
    FeishuIdentity,
    LoginGrant,
    UserPersonLink,
)
from modules.iam.services import business_permissions_enabled
from modules.organization.models import CompanyCalendarDay, Organization, Position
from modules.payroll import services as payroll_services
from modules.payroll.cli import (
    SPECS_BY_ID,
    cli_read,
    cli_upload_command_with_reference,
    cli_upload_result_from_reference,
    cli_write,
    cli_write_result,
)
from modules.payroll.models import (
    PayrollCommissionBatch,
    PayrollCommissionFinalResult,
    PayrollCommissionImportRow,
    PayrollEntity,
    PayrollPersonProfile,
    PayrollPmLossMonthlyEntry,
    PayrollProfileVersion,
    PayrollSensitiveAuditLog,
)

pytestmark = pytest.mark.django_db


def _make_xlsx(sheets: dict[str, list[list[object]]]) -> bytes:
    wb = Workbook()
    first = True
    for title, rows in sheets.items():
        ws = wb.active if first else wb.create_sheet(title=title)
        if first:
            ws.title = title
            first = False
        for row in rows:
            ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _setup_actors_and_company(settings=None):
    User = get_user_model()
    if settings is not None:
        settings.FEISHU_SSO_ENABLED = True
        settings.FEISHU_CLIENT_ID = "loop5-tests"
        settings.FEISHU_ALLOWED_TENANT_KEYS = ["loop5-tenant"]
    Organization.objects.filter(organization_type="COMPANY").delete()
    company = Organization.objects.create(
        organization_code="MC-LOOP5-CO",
        organization_name="沐晨测试总公司",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    dept = Organization.objects.create(
        organization_code="MC-LOOP5-DEPT",
        organization_name="财务薪酬部",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
        status="ACTIVE",
    )
    pos = Position.objects.create(
        position_code="MC-LOOP5-POS",
        position_name="薪酬专员",
        company=company,
        status="ACTIVE",
    )
    entity, _ = PayrollEntity.objects.get_or_create(
        code="MUCHEN",
        defaults={"name": "沐晨", "taxpayer_id": "91500000MUCHEN001", "is_enabled": True},
    )
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    assert business_permissions_enabled() is True

    admin = User.objects.create_user(username="loop5_admin", password="x", is_superuser=True)

    def _make_actor(username: str, emp_no: str, name: str, perms: tuple[str, ...]):
        user = User.objects.create_user(username=username, password="x", is_superuser=False)
        person = Person.objects.create(
            employee_no=emp_no,
            name=name,
            company=company,
            organization=dept,
            position=pos,
            employment_status="EMPLOYED",
            status="ACTIVE",
        )
        EmploymentAssignment.objects.create(
            person=person,
            company=company,
            organization=dept,
            position=pos,
            effective_from=date(2026, 1, 1),
            status="ACTIVE",
        )
        LoginGrant.objects.create(
            user=user,
            tenant_key="loop5-tenant",
            employee_no=emp_no,
            display_name=name,
        )
        FeishuIdentity.objects.create(
            user=user,
            app_id="loop5-tests",
            tenant_key="loop5-tenant",
            employee_no=emp_no,
            open_id=f"open-{emp_no}",
        )
        UserPersonLink.objects.create(user=user, person=person, created_by=admin)
        for code in perms:
            grant_operation(person, code, scope="all")
        return user

    plain_hr = _make_actor("loop5_plain_hr", "MCE50009000", "普通人事", ())
    view_only = _make_actor(
        "loop5_viewer", "MCE50009001", "只读账号人", ("payroll.view_commission_ledgers",)
    )
    manager = _make_actor(
        "loop5_manager",
        "MCE50009002",
        "维护账号人",
        ("payroll.view_commission_ledgers", "payroll.manage_commission_ledgers"),
    )
    return company, entity, admin, plain_hr, view_only, manager


def _populate_calendar_month(
    company: Organization,
    admin,
    year: int,
    month: int,
    *,
    working_dates: set[date],
    skip_dates: set[date] | None = None,
) -> None:
    skip = skip_dates or set()
    cur = date(year, month, 1)
    while cur.month == month:
        if cur not in skip:
            CompanyCalendarDay.objects.update_or_create(
                company=company,
                day=cur,
                defaults={
                    "is_working_day": cur in working_dates,
                    "source": "MANUAL",
                    "category": "MANUAL",
                    "updated_by": admin,
                },
            )
        cur += timedelta(days=1)


def _create_person(
    employee_no: str | None,
    name: str,
    *,
    employment_status: str | None = "EMPLOYED",
) -> Person:
    return Person.objects.create(
        employee_no=employee_no,
        name=name,
        employment_status=employment_status,
        status="ACTIVE",
    )


def _create_profile(
    person: Person,
    entity: PayrollEntity,
    *,
    pm_guarantee: Decimal | None = None,
    pm_until: date | None = None,
) -> PayrollPersonProfile:
    return PayrollPersonProfile.objects.create(
        person=person,
        payroll_entity=entity,
        salary_line="PROJECT_MONTHLY",
        pm_guaranteed_performance=pm_guarantee,
        pm_guaranteed_until=pm_until,
    )


def test_loop5_permission_isolation_and_null_person_fields(settings):
    _company, _entity, _admin, plain_hr, view_only, manager = _setup_actors_and_company(settings)
    # Dirty Person rows with None employee_no and None employment_status
    _create_person(None, "空工号员工", employment_status=None)
    _create_person("MCE50000000", "空在职状态员工", employment_status=None)
    p_valid = _create_person("MCE50000001", "正常员工", employment_status="EMPLOYED")

    # Plain HR without independent payroll commission permission -> 403 on all reads & writes
    with pytest.raises(PermissionDenied):
        payroll_services.commissions_overview(plain_hr, month="2026-11")
    with pytest.raises(PermissionDenied):
        payroll_services.list_pm_loss_entries(plain_hr, month="2026-11")
    with pytest.raises(PermissionDenied):
        payroll_services.list_positive_manager_pool(plain_hr, month="2026-11")
    with pytest.raises(PermissionDenied):
        payroll_services.calculate_commissions_for_month(plain_hr, month="2026-11")

    # View-only user can read all endpoints and person options (incl. null employment_status)
    ov = payroll_services.commissions_overview(view_only, month="2026-11")
    assert ov["capabilities"] == {"can_view": True, "can_manage": False}
    opts = payroll_services.list_pm_loss_person_options(view_only, month="2026-11")
    assert any(
        item["person_name"] == "空在职状态员工" and item["employment_status"] == ""
        for item in opts["items"]
    )

    # View-only user blocked from write operations -> 403
    with pytest.raises(PermissionDenied):
        payroll_services.calculate_commissions_for_month(view_only, month="2026-11")
    with pytest.raises(PermissionDenied):
        payroll_services.save_pm_loss_entry(
            view_only,
            person_id=p_valid.pk,
            month="2026-11",
            opening_balance=Decimal("100.00"),
            new_loss_amount=Decimal("0.00"),
            offset_amount=Decimal("0.00"),
            basis_note="无权限测试",
        )

    # Manager has can_manage=True
    ov_mgr = payroll_services.commissions_overview(manager, month="2026-11")
    assert ov_mgr["capabilities"] == {"can_view": True, "can_manage": True}


def test_loop5_finance_import_validation_supersede_and_remarks(settings):
    _company, _entity, _admin, _plain_hr, _view_only, manager = _setup_actors_and_company(settings)
    pm_a = _create_person("MCE50000101", "张经理")
    pa_b = _create_person("MCE50000102", "李助理")

    # Corrupt workbook -> 422
    with pytest.raises(HttpError) as exc_corrupt:
        payroll_services.preview_commission_import(
            manager, month="2026-11", filename="broken.xlsx", raw_bytes=b"not-a-zip-file"
        )
    assert exc_corrupt.value.status_code == 422

    # Missing required columns -> 422
    missing_col_xlsx = _make_xlsx({"汇总": [["员工编号", "姓名"], ["MCE50000101", "张经理"]]})
    with pytest.raises(HttpError) as exc_missing:
        payroll_services.preview_commission_import(
            manager, month="2026-11", filename="missing.xlsx", raw_bytes=missing_col_xlsx
        )
    assert exc_missing.value.status_code == 422

    # Row-level errors: negative, name mismatch, unknown employee_no, invalid category, duplicate
    bad_xlsx = _make_xlsx(
        {
            "明细": [["无关页签"]],
            "汇总": [
                ["员工编号", "姓名", "人员类别", "财务实得提成", "备注"],
                ["MCE50000101", "张经理", "经理", "-300.00", "负数拦截"],
                ["MCE50000102", "李错误名", "助理", "500.00", "姓名不匹配"],
                ["MCE99999999", "不存在", "质检", "200.00", "工号不存在"],
                ["MCE50000101", "张经理", "总监", "100.00", "类别无效"],
                ["MCE50000102", "李助理", "助理", "400.00", "第一行"],
                ["MCE50000102", "李助理", "助理", "600.00", "重复行"],
            ],
        }
    )
    preview_bad = payroll_services.preview_commission_import(
        manager, month="2026-11", filename="bad.xlsx", raw_bytes=bad_xlsx
    )
    assert preview_bad["sheet_name"] == "汇总"
    assert preview_bad["can_confirm"] is False
    assert preview_bad["error_count"] == 5
    messages = [e["message"] for e in preview_bad["errors"]]
    assert any("亏损请登记至 PM 历史亏损台账，财务提成表不允许负数" in m for m in messages)
    assert any("姓名" in m and "不一致" in m for m in messages)
    assert any("不存在" in m for m in messages)
    assert any("人员类别" in m for m in messages)
    assert any("重复" in m for m in messages)

    with pytest.raises(HttpError) as exc_confirm_bad:
        payroll_services.confirm_commission_import(
            manager, month="2026-11", filename="bad.xlsx", raw_bytes=bad_xlsx
        )
    assert exc_confirm_bad.value.status_code == 422
    assert PayrollCommissionBatch.objects.count() == 0

    # Valid workbook (with trailing 合计 summary row skipped) -> confirm v1, then supersede with v2
    v1_xlsx = _make_xlsx(
        {
            "明细": [["ignored"]],
            "汇总": [
                ["员工编号", "姓名", "人员类别", "财务实得提成", "备注"],
                ["MCE50000101", "张经理", "项目经理", "3500.00", "首版"],
                ["MCE50000102", "李助理", "PA", "1200.00", ""],
                ["合计", "", "", "4700.00", "汇总行自动跳过"],
            ],
        }
    )
    preview_ok = payroll_services.preview_commission_import(
        manager, month="2026-11", filename="comm_v1.xlsx", raw_bytes=v1_xlsx
    )
    assert preview_ok["can_confirm"] is True
    assert preview_ok["valid_rows"] == 2
    assert preview_ok["total_commission"] == "4700.00"

    c1 = payroll_services.confirm_commission_import(
        manager, month="2026-11", filename="comm_v1.xlsx", raw_bytes=v1_xlsx, note="首版导入"
    )
    assert c1["batch"]["batch_version"] == 1
    assert c1["batch"]["status"] == "ACTIVE"
    assert c1["superseded_batch_id"] is None

    # CSV re-import supersedes v1
    v2_csv = (
        "员工编号,姓名,人员类别,财务实得提成,备注\n"
        "MCE50000101,张经理,经理,3800.00,=SUM(A1)\n"
        "MCE50000102,李助理,助理,1200.00,无调整\n"
    ).encode("utf-8-sig")
    c2 = payroll_services.confirm_commission_import(
        manager, month="2026-11", filename="comm_v2.csv", raw_bytes=v2_csv, note="修正版"
    )
    assert c2["batch"]["batch_version"] == 2
    assert c2["superseded_batch_id"] == c1["batch"]["id"]
    old_batch = PayrollCommissionBatch.objects.get(pk=c1["batch"]["id"])
    assert old_batch.status == PayrollCommissionBatch.Status.SUPERSEDED

    # Update row remarks
    row_pm = PayrollCommissionImportRow.objects.get(batch_id=c2["batch"]["id"], person=pm_a)
    updated_row = payroll_services.update_commission_row_remarks(
        manager, row_id=row_pm.pk, remarks="共同负责 6:4 拆分说明"
    )
    assert updated_row["remarks"] == "共同负责 6:4 拆分说明"
    assert PayrollCommissionImportRow.objects.filter(
        batch_id=c2["batch"]["id"], person=pa_b
    ).exists()


def test_loop5_pm_loss_opening_cascade_optimistic_lock_and_zero_double_deduction(settings):
    company, entity, admin, _plain_hr, _view_only, manager = _setup_actors_and_company(settings)
    pm_a = _create_person("MCE50000201", "赵经理")
    _create_profile(pm_a, entity, pm_guarantee=Decimal("2000.00"), pm_until=date(2026, 12, 31))

    # Bad opening import blocks whole batch
    bad_opening = _make_xlsx(
        {
            "Sheet1": [
                ["员工编号", "姓名", "期初待抵扣亏损额", "依据说明"],
                ["MCE50000201", "赵经理", "-50", "负数非法"],
            ]
        }
    )
    bad_out = payroll_services.import_pm_loss_opening(
        manager, month="2026-10", filename="bad_opening.xlsx", raw_bytes=bad_opening
    )
    assert bad_out["error_count"] == 1
    assert bad_out["imported_count"] == 0
    assert bad_out["batch_id"] is None
    assert PayrollPmLossMonthlyEntry.objects.count() == 0

    # Valid opening import for 2026-10 (opening 3000.00)
    ok_opening = _make_xlsx(
        {
            "Sheet1": [
                ["员工编号", "姓名", "期初待抵扣亏损额", "依据说明"],
                ["MCE50000201", "赵经理", "3000.00", "2026年历史累计未结亏损"],
            ]
        }
    )
    ok_out = payroll_services.import_pm_loss_opening(
        manager, month="2026-10", filename="opening_202610.xlsx", raw_bytes=ok_opening
    )
    assert ok_out["error_count"] == 0
    assert ok_out["imported_count"] == 1
    assert ok_out["total_opening_balance"] == "3000.00"

    # Save 2026-11 manual entry without passing opening_balance -> auto-carries 3000.00
    nov_entry = payroll_services.save_pm_loss_entry(
        manager,
        person_id=pm_a.pk,
        month="2026-11",
        opening_balance=None,
        new_loss_amount=Decimal("200.00"),
        offset_amount=Decimal("1000.00"),
        basis_note="11月线下抵扣1000，新增项目扣款200",
    )
    assert nov_entry["opening_balance"] == "3000.00"
    assert nov_entry["ending_balance"] == "2200.00"
    assert nov_entry["version"] == 1

    # Save 2026-12 entry -> auto-carries 2200.00, offset 5000 floors at 0.00
    dec_entry = payroll_services.save_pm_loss_entry(
        manager,
        person_id=pm_a.pk,
        month="2026-12",
        opening_balance=None,
        new_loss_amount=Decimal("0.00"),
        offset_amount=Decimal("5000.00"),
        basis_note="12月全额结清",
    )
    assert dec_entry["opening_balance"] == "2200.00"
    assert dec_entry["ending_balance"] == "0.00"

    # Optimistic lock conflict on stale version
    with pytest.raises(HttpError) as exc_conflict:
        payroll_services.save_pm_loss_entry(
            manager,
            person_id=pm_a.pk,
            month="2026-11",
            opening_balance=Decimal("3000.00"),
            new_loss_amount=Decimal("0.00"),
            offset_amount=Decimal("500.00"),
            basis_note="旧版本覆盖测试",
            version=99,
        )
    assert exc_conflict.value.status_code == 409

    # Updating 2026-10 cascades opening_balance into 2026-11 and 2026-12
    oct_entry = PayrollPmLossMonthlyEntry.objects.get(person=pm_a, month=date(2026, 10, 1))
    payroll_services.save_pm_loss_entry(
        manager,
        person_id=pm_a.pk,
        month="2026-10",
        opening_balance=Decimal("4000.00"),
        new_loss_amount=Decimal("0.00"),
        offset_amount=Decimal("0.00"),
        basis_note="修正10月期初为4000",
        version=oct_entry.version,
    )
    nov_after = PayrollPmLossMonthlyEntry.objects.get(person=pm_a, month=date(2026, 11, 1))
    dec_after = PayrollPmLossMonthlyEntry.objects.get(person=pm_a, month=date(2026, 12, 1))
    assert nov_after.opening_balance == Decimal("4000.00")
    assert nov_after.ending_balance == Decimal("3200.00")
    assert dec_after.opening_balance == Decimal("3200.00")
    assert dec_after.ending_balance == Decimal("0.00")

    # Import 2026-11 commission 3500 for pm_a -> triggers loss alert with ZERO double deduction
    comm_csv = (
        "员工编号,姓名,人员类别,财务实得提成,备注\nMCE50000201,赵经理,经理,3500.00,财务净提成\n"
    ).encode("utf-8-sig")
    confirmed = payroll_services.confirm_commission_import(
        manager, month="2026-11", filename="nov_comm.csv", raw_bytes=comm_csv
    )
    assert confirmed["batch"]["loss_alert_count"] == 1

    # Populate 2026-11 calendar (20 working days) and calculate
    workdays = {date(2026, 11, d) for d in range(1, 21)}
    _populate_calendar_month(company, admin, 2026, 11, working_dates=workdays)
    calc = payroll_services.calculate_commissions_for_month(manager, month="2026-11")
    assert calc["total_finance_commission"] == "3500.00"
    assert calc["total_final_commission"] == "3500.00"  # ZERO double deduction!

    final_row = PayrollCommissionFinalResult.objects.get(month=date(2026, 11, 1), person=pm_a)
    assert final_row.finance_commission == Decimal("3500.00")
    assert final_row.final_commission == Decimal("3500.00")
    assert final_row.has_unsettled_loss_alert is True
    assert final_row.unsettled_loss_balance == Decimal("3200.00")

    # Acknowledge loss alert -> reflects immediately in results view without altering amounts
    imp_row = PayrollCommissionImportRow.objects.get(batch_id=confirmed["batch"]["id"], person=pm_a)
    ack = payroll_services.acknowledge_commission_loss_alert(
        manager, row_id=imp_row.pk, note="财务已线下核对抵扣"
    )
    assert ack["loss_alert_acknowledged"] is True
    res_list = payroll_services.list_commission_results(manager, month="2026-11")
    assert res_list["items"][0]["loss_alert_acknowledged"] is True
    assert res_list["items"][0]["loss_alert_ack_note"] == "财务已线下核对抵扣"
    assert res_list["items"][0]["final_commission"] == "3500.00"


def test_loop5_offer_guarantee_proration_fail_closed_pool_and_exports(settings):
    company, entity, admin, _plain_hr, _view_only, manager = _setup_actors_and_company(settings)

    # Create 7 people covering every proration & boundary case
    pm_a = _create_person(
        "MCE50000301", "甲经理"
    )  # mid-month guarantee (11/22 of 4000 = 2000) < finance 3500 -> FINANCE_COMMISSION
    pm_b = _create_person(
        "MCE50000302", "乙经理"
    )  # mid-month guarantee (11/22 of 5000 = 2500) > finance 1800 -> OFFER_GUARANTEE
    pm_c = _create_person(
        "MCE50000303", "丙未带项目经理"
    )  # not in finance table, active guarantee 3000 -> GUARANTEE_NO_PROJECT
    pm_d = _create_person(
        "MCE50000304", "丁已过期经理"
    )  # guarantee expired 2026-10-31 -> excluded from guarantee
    pm_e = _create_person(
        "MCE50000305", "戊已离职经理", employment_status="LEFT"
    )  # departed before Nov -> excluded
    pa_f = _create_person("MCE50000306", "己助理")  # ASSISTANT -> never gets Offer guarantee
    qa_g = _create_person("MCE50000307", "庚质检")  # QA -> never gets Offer guarantee

    Resignation.objects.create(person=pm_e, last_working_date=date(2026, 10, 25))

    prof_a = _create_profile(
        pm_a, entity, pm_guarantee=Decimal("1000.00"), pm_until=date(2026, 11, 15)
    )
    # Active PayrollProfileVersion overrides base profile guarantee from 1000 -> 4000
    PayrollProfileVersion.objects.create(
        profile=prof_a,
        payroll_entity=entity,
        version_no=1,
        effective_from=date(2026, 11, 1),
        effective_to=None,
        salary_line="PROJECT_MONTHLY",
        pm_guaranteed_performance=Decimal("4000.00"),
        pm_guaranteed_until=date(2026, 11, 15),
    )
    _create_profile(pm_b, entity, pm_guarantee=Decimal("5000.00"), pm_until=date(2026, 11, 15))
    _create_profile(pm_c, entity, pm_guarantee=Decimal("3000.00"), pm_until=date(2026, 12, 31))
    _create_profile(pm_d, entity, pm_guarantee=Decimal("6000.00"), pm_until=date(2026, 10, 31))
    _create_profile(pm_e, entity, pm_guarantee=Decimal("4000.00"), pm_until=date(2026, 12, 31))
    # Even if assistant/QA profile has pm_guaranteed_performance, they never receive guarantee
    _create_profile(pa_f, entity, pm_guarantee=Decimal("3000.00"), pm_until=date(2026, 12, 31))
    _create_profile(qa_g, entity, pm_guarantee=Decimal("3000.00"), pm_until=date(2026, 12, 31))

    # Import finance commission for pm_a (3500), pm_b (1800), pa_f (1200), qa_g (900)
    # Include formula-injection remark "=SUM(A1)" to verify CSV export escaping
    comm_csv = (
        "员工编号,姓名,人员类别,财务实得提成,备注\n"
        "MCE50000301,甲经理,经理,3500.00,=SUM(A1)\n"
        "MCE50000302,乙经理,经理,1800.00,正常\n"
        "MCE50000306,己助理,助理,1200.00,助理提成\n"
        "MCE50000307,庚质检,质检,900.00,质检提成\n"
    ).encode("utf-8-sig")
    payroll_services.confirm_commission_import(
        manager, month="2026-11", filename="nov_all.csv", raw_bytes=comm_csv
    )

    # 1. Fail-closed: missing calendar days -> 422
    with pytest.raises(HttpError) as exc_missing_cal:
        payroll_services.calculate_commissions_for_month(manager, month="2026-11")
    assert exc_missing_cal.value.status_code == 422
    assert "工作日历" in str(exc_missing_cal.value.message)

    # 2. Fail-closed: full month with 0 working days -> 422
    _populate_calendar_month(company, admin, 2026, 11, working_dates=set())
    with pytest.raises(HttpError) as exc_zero_cal:
        payroll_services.calculate_commissions_for_month(manager, month="2026-11")
    assert exc_zero_cal.value.status_code == 422
    assert "工作日" in str(exc_zero_cal.value.message)

    # 3. Full 2026-11 calendar: exactly 22 working days, with 11 working days on/before 2026-11-15
    first_half_workdays = {date(2026, 11, d) for d in range(1, 12)}  # 11 days <= Nov 15
    second_half_workdays = {date(2026, 11, d) for d in range(16, 27)}  # 11 days > Nov 15
    _populate_calendar_month(
        company, admin, 2026, 11, working_dates=first_half_workdays | second_half_workdays
    )

    calc = payroll_services.calculate_commissions_for_month(manager, month="2026-11")
    assert calc["month_working_days"] == 22
    # Included: pm_a, pm_b, pa_f, qa_g, pm_c (5 total; pm_d expired, pm_e departed)
    assert calc["result_count"] == 5
    assert calc["guarantee_hit_count"] == 1  # pm_b (OFFER_GUARANTEE)
    assert calc["guarantee_no_project_count"] == 1  # pm_c (GUARANTEE_NO_PROJECT)
    assert calc["positive_manager_pool_count"] == 2  # ONLY pm_a and pm_b!

    by_emp = {
        r.employee_no_snapshot: r
        for r in PayrollCommissionFinalResult.objects.filter(month=date(2026, 11, 1))
    }
    assert set(by_emp.keys()) == {
        "MCE50000301",
        "MCE50000302",
        "MCE50000303",
        "MCE50000306",
        "MCE50000307",
    }

    # PM A: 4000 * 11 / 22 = 2000 < 3500 -> FINANCE_COMMISSION 3500
    assert by_emp["MCE50000301"].guarantee_working_days == 11
    assert by_emp["MCE50000301"].prorated_guarantee == Decimal("2000.00")
    assert (
        by_emp["MCE50000301"].hit_source
        == PayrollCommissionFinalResult.HitSource.FINANCE_COMMISSION
    )
    assert by_emp["MCE50000301"].final_commission == Decimal("3500.00")

    # PM B: 5000 * 11 / 22 = 2500 > 1800 -> OFFER_GUARANTEE 2500
    assert by_emp["MCE50000302"].guarantee_working_days == 11
    assert by_emp["MCE50000302"].prorated_guarantee == Decimal("2500.00")
    assert (
        by_emp["MCE50000302"].hit_source == PayrollCommissionFinalResult.HitSource.OFFER_GUARANTEE
    )
    assert by_emp["MCE50000302"].final_commission == Decimal("2500.00")

    # PM C: full month 22/22 -> 3000 -> GUARANTEE_NO_PROJECT
    assert by_emp["MCE50000303"].guarantee_working_days == 22
    assert by_emp["MCE50000303"].prorated_guarantee == Decimal("3000.00")
    assert (
        by_emp["MCE50000303"].hit_source
        == PayrollCommissionFinalResult.HitSource.GUARANTEE_NO_PROJECT
    )
    assert by_emp["MCE50000303"].final_commission == Decimal("3000.00")
    assert by_emp["MCE50000303"].finance_commission == Decimal("0.00")

    # Assistant & QA: NEVER get Offer guarantee
    assert by_emp["MCE50000306"].prorated_guarantee == Decimal("0.00")
    assert by_emp["MCE50000306"].final_commission == Decimal("1200.00")
    assert by_emp["MCE50000307"].prorated_guarantee == Decimal("0.00")
    assert by_emp["MCE50000307"].final_commission == Decimal("900.00")

    # Exported read-only Phase 2 pool service strictly excludes PA, QA, and 0-commission PM C
    pool_direct = payroll_services.read_positive_manager_commission_pool("2026-11")
    assert pool_direct["total"] == 2
    assert pool_direct["total_finance_commission"] == "5300.00"  # 3500 + 1800
    assert [row["employee_no"] for row in pool_direct["items"]] == ["MCE50000301", "MCE50000302"]
    assert [row["rank"] for row in pool_direct["items"]] == [1, 2]

    # Export 1: final commissions CSV (BOM + formula escaping + sensitive audit)
    exp_final = payroll_services.export_final_commissions_csv(manager, month="2026-11")
    assert exp_final["filename"] == "pm-commissions-final-2026-11.csv"
    assert exp_final["row_count"] == 5
    assert exp_final["content_csv"].startswith("\ufeff")
    assert "'=SUM(A1)" in exp_final["content_csv"]
    assert PayrollSensitiveAuditLog.objects.filter(pk=exp_final["audit_log_id"]).exists()

    # Export 2: positive manager pool CSV
    exp_pool = payroll_services.export_positive_manager_pool_csv(manager, month="2026-11")
    assert exp_pool["filename"] == "positive-manager-commission-pool-2026-11.csv"
    assert exp_pool["row_count"] == 2
    assert "MCE50000301" in exp_pool["content_csv"]
    assert "MCE50000302" in exp_pool["content_csv"]
    assert "MCE50000303" not in exp_pool["content_csv"]
    assert "MCE50000306" not in exp_pool["content_csv"]
    assert "MCE50000307" not in exp_pool["content_csv"]

    # Audit hygiene: BusinessOperation MUST NOT contain plaintext commission amounts or CSV
    ops = BusinessOperation.objects.filter(object_type="payroll_commission_ledger")
    assert ops.count() >= 3
    for op in ops:
        serialized = f"{op.before}{op.after}"
        assert "3500.00" not in serialized
        assert "content_csv" not in serialized


def test_loop5_cli_commands_and_non_sensitive_replay(settings):
    company, entity, admin, _plain_hr, _view_only, manager = _setup_actors_and_company(settings)
    pm_a = _create_person("MCE50000401", "钱经理")
    _create_profile(pm_a, entity, pm_guarantee=Decimal("2500.00"), pm_until=date(2026, 12, 31))
    _populate_calendar_month(
        company, admin, 2026, 11, working_dates={date(2026, 11, d) for d in range(1, 22)}
    )

    expected_cli_ids = {
        "payroll.commissions.overview",
        "payroll.commissions.batches.list",
        "payroll.commissions.results.list",
        "payroll.commissions.pm-losses.list",
        "payroll.commissions.pm-losses.person-options",
        "payroll.commissions.positive-manager-pool.list",
        "payroll.commissions.import.preview",
        "payroll.commissions.import.confirm",
        "payroll.commissions.pm-losses.opening-import",
        "payroll.commissions.import-rows.remarks",
        "payroll.commissions.import-rows.acknowledge-loss",
        "payroll.commissions.pm-losses.save",
        "payroll.commissions.calculate",
        "payroll.commissions.export.final",
        "payroll.commissions.export.positive-manager-pool",
    }
    assert expected_cli_ids.issubset(set(SPECS_BY_ID.keys()))

    # CLI upload confirm + non-sensitive reference check
    csv_bytes = (
        "员工编号,姓名,人员类别,财务实得提成,备注\nMCE50000401,钱经理,经理,3200.00,CLI导入\n"
    ).encode("utf-8-sig")
    upload_file = SimpleUploadedFile("cli.csv", csv_bytes, content_type="text/csv")
    ref_confirm, out_confirm = cli_upload_command_with_reference(
        manager,
        "payroll.commissions.import.confirm",
        {"month": "2026-11", "note": "cli", "file": "cli.csv"},
        idempotency_key="loop5-cli-confirm-1",
        operation_revision="rev1",
        upload=upload_file,
        grant_id=None,
        request_id="req-loop5-1",
    )
    assert out_confirm["batch"]["batch_version"] == 1
    assert "3200.00" not in str(ref_confirm)
    replay_confirm = cli_upload_result_from_reference(
        manager, "payroll.commissions.import.confirm", ref_confirm
    )
    assert replay_confirm["batch"]["id"] == out_confirm["batch"]["id"]

    # CLI write calculate + replay
    ref_calc, out_calc = cli_write(manager, "payroll.commissions.calculate", {"month": "2026-11"})
    assert out_calc["result_count"] == 1
    assert "3200.00" not in str(ref_calc)
    replay_calc = cli_write_result(manager, "payroll.commissions.calculate", ref_calc)
    assert replay_calc["month"] == "2026-11"
    assert replay_calc["result_count"] == 1

    # CLI export final + non-sensitive reference check + replay
    ref_exp, out_exp = cli_write(manager, "payroll.commissions.export.final", {"month": "2026-11"})
    assert "content_csv" not in ref_exp
    assert "3200.00" not in str(ref_exp)
    replay_exp = cli_write_result(manager, "payroll.commissions.export.final", ref_exp)
    assert replay_exp["filename"] == out_exp["filename"]
    assert replay_exp["export_sha256"] == out_exp["export_sha256"]
    assert replay_exp["audit_log_id"] == out_exp["audit_log_id"]
    assert replay_exp["content_csv"] == ""  # Never persists/replays sensitive CSV plaintext

    # CLI read overview & pool
    ov = cli_read(manager, "payroll.commissions.overview", {"month": "2026-11"})
    assert ov["positive_manager_pool_count"] == 1
    pool = cli_read(manager, "payroll.commissions.positive-manager-pool.list", {"month": "2026-11"})
    assert pool["total"] == 1
