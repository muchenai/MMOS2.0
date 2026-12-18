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


def test_loop5_audit_p0_reimport_clears_final_results_and_superseded_readonly(settings):
    """P0-1 & P1-2: 重导提成表（V1→V2）清空旧最终核算结果并禁止编辑/复核已作废批次。"""
    company, entity, admin, _plain_hr, _view_only, manager = _setup_actors_and_company(settings)
    pm_a = _create_person("MCE50000501", "周经理")
    _create_person("MCE50000502", "吴经理")
    _create_profile(pm_a, entity, pm_guarantee=Decimal("2000.00"), pm_until=date(2026, 12, 31))
    _populate_calendar_month(
        company, admin, 2026, 11, working_dates={date(2026, 11, d) for d in range(1, 23)}
    )
    # 先录一笔未结亏损使 V1 产生提醒
    payroll_services.save_pm_loss_entry(
        manager,
        person_id=pm_a.pk,
        month="2026-10",
        opening_balance=Decimal("800.00"),
        new_loss_amount=Decimal("0.00"),
        offset_amount=Decimal("0.00"),
        basis_note="10月未结亏损",
    )

    v1_csv = (
        "员工编号,姓名,人员类别,财务实得提成,备注\nMCE50000501,周经理,经理,3000.00,V1\n".encode(
            "utf-8-sig"
        )
    )
    c1 = payroll_services.confirm_commission_import(
        manager, month="2026-11", filename="v1.csv", raw_bytes=v1_csv
    )
    v1_row = PayrollCommissionImportRow.objects.get(batch_id=c1["batch"]["id"], person=pm_a)
    payroll_services.calculate_commissions_for_month(manager, month="2026-11")
    assert PayrollCommissionFinalResult.objects.filter(month=date(2026, 11, 1)).count() == 1

    # 重导 V2（换为吴经理 4500）-> 旧 V1 的最终核算结果必须清空
    v2_csv = (
        "员工编号,姓名,人员类别,财务实得提成,备注\nMCE50000502,吴经理,经理,4500.00,V2\n".encode(
            "utf-8-sig"
        )
    )
    c2 = payroll_services.confirm_commission_import(
        manager, month="2026-11", filename="v2.csv", raw_bytes=v2_csv
    )
    assert PayrollCommissionFinalResult.objects.filter(month=date(2026, 11, 1)).count() == 0
    audit = PayrollSensitiveAuditLog.objects.get(pk=c2["audit_log_id"])
    assert audit.detail_json["cleared_final_result_count"] == 1

    ov = payroll_services.commissions_overview(manager, month="2026-11")
    assert ov["has_final_results"] is False
    assert ov["total_finance_commission"] == "4500.00"
    pool = payroll_services.read_positive_manager_commission_pool("2026-11")
    assert [i["employee_no"] for i in pool["items"]] == ["MCE50000502"]
    with pytest.raises(HttpError) as exc_exp:
        payroll_services.export_final_commissions_csv(manager, month="2026-11")
    assert exc_exp.value.status_code == 409
    assert "执行保底就高核算" in str(exc_exp.value.message)

    # 已作废 V1 批次严禁修改备注或复核亏损提醒 -> 409
    with pytest.raises(HttpError) as exc_rem:
        payroll_services.update_commission_row_remarks(
            manager, row_id=v1_row.pk, remarks="篡改旧版"
        )
    assert exc_rem.value.status_code == 409
    with pytest.raises(HttpError) as exc_ack:
        payroll_services.acknowledge_commission_loss_alert(
            manager, row_id=v1_row.pk, note="复核旧版"
        )
    assert exc_ack.value.status_code == 409


def test_loop5_audit_p0_offer_guarantee_versions_eligibility_and_zero_holiday(settings):
    """P0-2 & P2-1 & P2-2: 版本不倒灌、月中版本切换折算、入离职过滤与 0 元节假日不占位。"""
    company, entity, admin, _plain_hr, _view_only, manager = _setup_actors_and_company(settings)

    # 1. 有版本历史且首版从 12 月起生效 -> 11 月绝不能回退主档保底倒灌
    pm_future_ver = _create_person("MCE50000601", "未来版本经理")
    p_fv = _create_profile(
        pm_future_ver, entity, pm_guarantee=Decimal("5000.00"), pm_until=date(2026, 12, 31)
    )
    PayrollProfileVersion.objects.create(
        profile=p_fv,
        payroll_entity=entity,
        version_no=1,
        effective_from=date(2026, 12, 1),
        effective_to=None,
        salary_line="PROJECT_MONTHLY",
        pm_guaranteed_performance=Decimal("5000.00"),
        pm_guaranteed_until=date(2026, 12, 31),
    )

    # 2. 有生效版本但 11 月版本保底为空 -> 绝不能回退主档保底
    pm_null_ver = _create_person("MCE50000602", "空保底版本经理")
    p_nv = _create_profile(
        pm_null_ver, entity, pm_guarantee=Decimal("5000.00"), pm_until=date(2026, 12, 31)
    )
    PayrollProfileVersion.objects.create(
        profile=p_nv,
        payroll_entity=entity,
        version_no=1,
        effective_from=date(2026, 11, 1),
        effective_to=None,
        salary_line="PROJECT_MONTHLY",
        pm_guaranteed_performance=None,
        pm_guaranteed_until=None,
    )

    # 3. 月中版本切换：11/1~11/15 保底 4000，11/16 起取消保底（None）-> 按前半月工作日折算
    pm_mid_switch = _create_person("MCE50000603", "月中切版经理")
    p_ms = _create_profile(pm_mid_switch, entity, pm_guarantee=None, pm_until=None)
    PayrollProfileVersion.objects.create(
        profile=p_ms,
        payroll_entity=entity,
        version_no=1,
        effective_from=date(2026, 11, 1),
        effective_to=date(2026, 11, 15),
        salary_line="PROJECT_MONTHLY",
        pm_guaranteed_performance=Decimal("4000.00"),
        pm_guaranteed_until=date(2026, 12, 31),
    )
    PayrollProfileVersion.objects.create(
        profile=p_ms,
        payroll_entity=entity,
        version_no=2,
        effective_from=date(2026, 11, 16),
        effective_to=None,
        salary_line="PROJECT_MONTHLY",
        pm_guaranteed_performance=None,
        pm_guaranteed_until=None,
    )

    # 4. 待入职、未来入职、离职中且上月最后工作日、已离职且无最后工作日 -> 全部排除
    pm_pending = _create_person("MCE50000604", "待入职经理", employment_status="PENDING_ONBOARDING")
    pm_future_hire = _create_person("MCE50000605", "下月入职经理", employment_status="EMPLOYED")
    pm_future_hire.hire_date = date(2026, 12, 5)
    pm_future_hire.save(update_fields=["hire_date"])
    pm_leaving_old = _create_person("MCE50000606", "上月离职中经理", employment_status="LEAVING")
    Resignation.objects.create(person=pm_leaving_old, last_working_date=date(2026, 10, 31))
    pm_left_nodate = _create_person("MCE50000607", "无日期离职经理", employment_status="LEFT")
    for p in (pm_pending, pm_future_hire, pm_leaving_old, pm_left_nodate):
        _create_profile(p, entity, pm_guarantee=Decimal("3000.00"), pm_until=date(2026, 12, 31))

    # 5. P2-1: 保底截止 11/02（但 11/01~11/02 全为休息日 -> 折算 0.00）且未导入 -> 不生成 0 元占位行
    pm_zero_hol = _create_person("MCE50000608", "节假日零元保底经理")
    _create_profile(
        pm_zero_hol, entity, pm_guarantee=Decimal("3000.00"), pm_until=date(2026, 11, 2)
    )

    # 6. P2-2: 财务提成=0 但有未结亏损 900 -> has_unsettled_loss_alert=False 且保留真实余额 900.00
    pm_zero_comm = _create_person("MCE50000609", "零提成有亏损经理")
    payroll_services.save_pm_loss_entry(
        manager,
        person_id=pm_zero_comm.pk,
        month="2026-10",
        opening_balance=Decimal("900.00"),
        new_loss_amount=Decimal("0.00"),
        offset_amount=Decimal("0.00"),
        basis_note="10月亏损",
    )
    comm_csv = (
        "员工编号,姓名,人员类别,财务实得提成,备注\nMCE50000609,零提成有亏损经理,经理,0.00,\n"
    ).encode("utf-8-sig")
    payroll_services.confirm_commission_import(
        manager, month="2026-11", filename="zero_comm.csv", raw_bytes=comm_csv
    )

    # 11/01~11/02 休息；11/03~11/12 共 10 个工作日；11/16~11/25 共 10 个工作日（总计 20 工作日）
    workdays = {date(2026, 11, d) for d in range(3, 13)} | {
        date(2026, 11, d) for d in range(16, 26)
    }
    _populate_calendar_month(company, admin, 2026, 11, working_dates=workdays)

    payroll_services.calculate_commissions_for_month(manager, month="2026-11")
    by_emp = {
        r.employee_no_snapshot: r
        for r in PayrollCommissionFinalResult.objects.filter(month=date(2026, 11, 1))
    }
    assert set(by_emp.keys()) == {"MCE50000603", "MCE50000609"}

    # 月中切版经理：10/20 * 4000 = 2000.00
    ms = by_emp["MCE50000603"]
    assert ms.guarantee_working_days == 10
    assert ms.month_working_days == 20
    assert ms.prorated_guarantee == Decimal("2000.00")
    assert ms.offer_guarantee_until == date(2026, 11, 15)
    assert ms.hit_source == PayrollCommissionFinalResult.HitSource.GUARANTEE_NO_PROJECT

    # 零提成有亏损经理：不报红灯，但保留真实未结亏损余额
    zc = by_emp["MCE50000609"]
    assert zc.has_unsettled_loss_alert is False
    assert zc.unsettled_loss_balance == Decimal("900.00")


def test_loop5_audit_p1_loss_alert_sync_cascade_audit_and_amount_bounds(settings):
    """P1-1/P2-3/P2-4/P2-5: 后补亏损同步预警免409、清零消警、级联审计、金额边界与汇总跳过。"""
    company, _entity, admin, _plain_hr, _view_only, manager = _setup_actors_and_company(settings)
    pm_a = _create_person("MCE50000701", "郑经理")
    _populate_calendar_month(
        company, admin, 2026, 11, working_dates={date(2026, 11, d) for d in range(1, 21)}
    )

    # 先导入 11 月提成（此时无历史亏损 -> 无预警）
    comm_csv = (
        "员工编号,姓名,人员类别,财务实得提成,备注\nMCE50000701,郑经理,经理,3000.00,\n".encode(
            "utf-8-sig"
        )
    )
    c1 = payroll_services.confirm_commission_import(
        manager, month="2026-11", filename="nov.csv", raw_bytes=comm_csv
    )
    assert c1["batch"]["loss_alert_count"] == 0
    imp_row = PayrollCommissionImportRow.objects.get(batch_id=c1["batch"]["id"], person=pm_a)
    assert imp_row.has_unsettled_loss_alert is False

    # 后补 10 月期初亏损（同时验证跳过 合计 汇总行）-> 自动点亮 11 月 ACTIVE 导入行预警
    opening_xlsx = _make_xlsx(
        {
            "Sheet1": [
                ["员工编号", "姓名", "期初待抵扣亏损额", "依据说明"],
                ["MCE50000701", "郑经理", "1500.00", "补录10月历史亏损"],
                ["合计", "", "1500.00", "汇总行跳过"],
            ]
        }
    )
    op_out = payroll_services.import_pm_loss_opening(
        manager, month="2026-10", filename="open_10.xlsx", raw_bytes=opening_xlsx
    )
    assert op_out["error_count"] == 0
    assert op_out["imported_count"] == 1

    imp_row.refresh_from_db()
    batch = PayrollCommissionBatch.objects.get(pk=c1["batch"]["id"])
    assert imp_row.has_unsettled_loss_alert is True
    assert imp_row.unsettled_loss_snapshot == Decimal("1500.00")
    assert batch.loss_alert_count == 1

    # 立即确认复核不再 409！
    ack = payroll_services.acknowledge_commission_loss_alert(
        manager, row_id=imp_row.pk, note="后补亏损已线下核对"
    )
    assert ack["loss_alert_acknowledged"] is True

    # 11 月录入抵扣 500（剩 1000）-> 仍预警且保留已有复核记录；12 月录入 0 抵扣
    payroll_services.save_pm_loss_entry(
        manager,
        person_id=pm_a.pk,
        month="2026-11",
        opening_balance=None,
        new_loss_amount=Decimal("0.00"),
        offset_amount=Decimal("500.00"),
        basis_note="11月抵扣500",
    )
    payroll_services.save_pm_loss_entry(
        manager,
        person_id=pm_a.pk,
        month="2026-12",
        opening_balance=None,
        new_loss_amount=Decimal("0.00"),
        offset_amount=Decimal("0.00"),
        basis_note="12月结转",
    )
    imp_row.refresh_from_db()
    assert imp_row.has_unsettled_loss_alert is True
    assert imp_row.unsettled_loss_snapshot == Decimal("1000.00")
    assert imp_row.loss_alert_acknowledged is True

    # 11 月改全额抵扣 1500（期末 0.00）-> 11 月自动消警并清空复核，且审计记录 12 月级联差异
    nov_entry = PayrollPmLossMonthlyEntry.objects.get(person=pm_a, month=date(2026, 11, 1))
    payroll_services.save_pm_loss_entry(
        manager,
        person_id=pm_a.pk,
        month="2026-11",
        opening_balance=Decimal("1500.00"),
        new_loss_amount=Decimal("0.00"),
        offset_amount=Decimal("1500.00"),
        basis_note="11月全额结清",
        version=nov_entry.version,
    )
    imp_row.refresh_from_db()
    batch.refresh_from_db()
    assert imp_row.has_unsettled_loss_alert is False
    assert imp_row.loss_alert_acknowledged is False
    assert imp_row.loss_alert_ack_note == ""
    assert batch.loss_alert_count == 0
    latest_audit = (
        PayrollSensitiveAuditLog.objects.filter(action="payroll_commission.pm_loss_entry_saved")
        .order_by("-id")
        .first()
    )
    assert latest_audit is not None
    assert len(latest_audit.detail_json["cascaded_months"]) == 1
    assert latest_audit.detail_json["cascaded_months"][0]["month"] == "2026-12"
    assert latest_audit.detail_json["cascaded_months"][0]["after_ending_balance"] == "0.00"

    # P2-4: -0.001 不可被舍入为 0.00 逃过负数校验；超出 9999999999.99 被拦截
    edge_csv = (
        "员工编号,姓名,人员类别,财务实得提成,备注\n"
        "MCE50000701,郑经理,经理,-0.001,极小负数\n"
        "MCE50000701,郑经理,助理,10000000000.00,超大溢出\n"
    ).encode("utf-8-sig")
    prev_edge = payroll_services.preview_commission_import(
        manager, month="2026-12", filename="edge.csv", raw_bytes=edge_csv
    )
    assert prev_edge["can_confirm"] is False
    assert prev_edge["error_count"] == 2
    msgs = [e["message"] for e in prev_edge["errors"]]
    assert any("不允许负数" in m for m in msgs)
    assert any("超出允许上限" in m for m in msgs)


def test_loop5_audit_round2_multi_version_segments_and_ending_ceiling(settings):
    """二轮复验回归：多版本分段累加（例A/B/C）与 PM 亏损期末余额超上限 422 防护。"""
    company, entity, admin, _plain_hr, _view_only, manager = _setup_actors_and_company(settings)

    # 例 A：月中转正继承保底 -> 全月 20/20 工作日应享完整 4000.00，不被腰斩
    pm_a = _create_person("MCE50000801", "例A转正继承经理")
    prof_a = _create_profile(
        pm_a, entity, pm_guarantee=Decimal("4000.00"), pm_until=date(2026, 12, 31)
    )
    PayrollProfileVersion.objects.create(
        profile=prof_a,
        payroll_entity=entity,
        version_no=1,
        effective_from=date(2026, 10, 1),
        effective_to=date(2026, 11, 15),
        salary_line="PROJECT_MONTHLY",
        pm_guaranteed_performance=Decimal("4000.00"),
        pm_guaranteed_until=date(2026, 12, 31),
    )
    PayrollProfileVersion.objects.create(
        profile=prof_a,
        payroll_entity=entity,
        version_no=2,
        effective_from=date(2026, 11, 16),
        effective_to=None,
        salary_line="PROJECT_MONTHLY",
        pm_guaranteed_performance=Decimal("4000.00"),
        pm_guaranteed_until=date(2026, 12, 31),
    )

    # 例 B：保底 11/15 到期后，11/20 调薪产生新版本 -> 仍保留前半月 10/20 折算 2000.00
    pm_b = _create_person("MCE50000802", "例B到期后调薪经理")
    prof_b = _create_profile(
        pm_b, entity, pm_guarantee=Decimal("4000.00"), pm_until=date(2026, 11, 15)
    )
    PayrollProfileVersion.objects.create(
        profile=prof_b,
        payroll_entity=entity,
        version_no=1,
        effective_from=date(2026, 10, 1),
        effective_to=date(2026, 11, 19),
        salary_line="PROJECT_MONTHLY",
        pm_guaranteed_performance=Decimal("4000.00"),
        pm_guaranteed_until=date(2026, 11, 15),
    )
    PayrollProfileVersion.objects.create(
        profile=prof_b,
        payroll_entity=entity,
        version_no=2,
        effective_from=date(2026, 11, 20),
        effective_to=None,
        salary_line="PROJECT_MONTHLY",
        pm_guaranteed_performance=Decimal("4000.00"),
        pm_guaranteed_until=date(2026, 11, 15),
    )

    # 例 C：月中保底调标（前半月 3000，后半月 5000）-> 10/20*3000 + 10/20*5000 = 4000.00
    pm_c = _create_person("MCE50000803", "例C月中调标经理")
    prof_c = _create_profile(pm_c, entity, pm_guarantee=Decimal("5000.00"), pm_until=None)
    PayrollProfileVersion.objects.create(
        profile=prof_c,
        payroll_entity=entity,
        version_no=1,
        effective_from=date(2026, 11, 1),
        effective_to=date(2026, 11, 15),
        salary_line="PROJECT_MONTHLY",
        pm_guaranteed_performance=Decimal("3000.00"),
        pm_guaranteed_until=None,
    )
    PayrollProfileVersion.objects.create(
        profile=prof_c,
        payroll_entity=entity,
        version_no=2,
        effective_from=date(2026, 11, 16),
        effective_to=None,
        salary_line="PROJECT_MONTHLY",
        pm_guaranteed_performance=Decimal("5000.00"),
        pm_guaranteed_until=None,
    )

    # 11/03~11/12 共 10 工作日，11/16~11/25 共 10 工作日（总计 20 工作日）
    workdays = {date(2026, 11, d) for d in range(3, 13)} | {
        date(2026, 11, d) for d in range(16, 26)
    }
    _populate_calendar_month(company, admin, 2026, 11, working_dates=workdays)

    payroll_services.calculate_commissions_for_month(manager, month="2026-11")
    by_emp = {
        r.employee_no_snapshot: r
        for r in PayrollCommissionFinalResult.objects.filter(month=date(2026, 11, 1))
    }
    assert set(by_emp.keys()) == {"MCE50000801", "MCE50000802", "MCE50000803"}

    assert by_emp["MCE50000801"].guarantee_working_days == 20
    assert by_emp["MCE50000801"].prorated_guarantee == Decimal("4000.00")
    assert by_emp["MCE50000801"].offer_guarantee_until == date(2026, 12, 31)

    assert by_emp["MCE50000802"].guarantee_working_days == 10
    assert by_emp["MCE50000802"].prorated_guarantee == Decimal("2000.00")
    assert by_emp["MCE50000802"].offer_guarantee_until == date(2026, 11, 15)

    assert by_emp["MCE50000803"].guarantee_working_days == 20
    assert by_emp["MCE50000803"].prorated_guarantee == Decimal("4000.00")
    assert by_emp["MCE50000803"].offer_monthly_guarantee == Decimal("5000.00")
    assert by_emp["MCE50000803"].offer_guarantee_until is None

    # 期末待抵扣亏损余额超 MAX_MONEY_AMOUNT -> 直接与级联均抛出 422（不触发数据库 500）
    with pytest.raises(HttpError) as exc_direct_overflow:
        payroll_services.save_pm_loss_entry(
            manager,
            person_id=pm_a.pk,
            month="2026-10",
            opening_balance=Decimal("9000000000.00"),
            new_loss_amount=Decimal("2000000000.00"),
            offset_amount=Decimal("0.00"),
            basis_note="直接超限测试",
        )
    assert exc_direct_overflow.value.status_code == 422
    assert "超出允许上限" in str(exc_direct_overflow.value.message)

    # 级联超限：10月50亿 + 11月新增40亿（期末90亿），10月改70亿 -> 11月级联110亿超限422
    oct_row = payroll_services.save_pm_loss_entry(
        manager,
        person_id=pm_a.pk,
        month="2026-10",
        opening_balance=Decimal("5000000000.00"),
        new_loss_amount=Decimal("0.00"),
        offset_amount=Decimal("0.00"),
        basis_note="10月50亿",
    )
    payroll_services.save_pm_loss_entry(
        manager,
        person_id=pm_a.pk,
        month="2026-11",
        opening_balance=None,
        new_loss_amount=Decimal("4000000000.00"),
        offset_amount=Decimal("0.00"),
        basis_note="11月新增40亿",
    )
    with pytest.raises(HttpError) as exc_cascade_overflow:
        payroll_services.save_pm_loss_entry(
            manager,
            person_id=pm_a.pk,
            month="2026-10",
            opening_balance=Decimal("7000000000.00"),
            new_loss_amount=Decimal("0.00"),
            offset_amount=Decimal("0.00"),
            basis_note="触发11月级联超限",
            version=oct_row["version"],
        )
    assert exc_cascade_overflow.value.status_code == 422
    assert "超出允许上限" in str(exc_cascade_overflow.value.message)


def test_commissions_operator_names_resolve_real_name_instead_of_feishu_username(settings):
    """BUG-4 回归：当操作人 username 为 feishu_xxx 时，亏损台账与提成批次均返回关联人员真实姓名。"""
    company, _entity, admin, _plain_hr, _viewer, _manager = _setup_actors_and_company(settings)
    dept = Organization.objects.get(organization_code="MC-LOOP5-DEPT")
    pos = Position.objects.get(position_code="MC-LOOP5-POS")
    User = get_user_model()

    operator_person = Person.objects.create(
        employee_no="MCE50000999",
        name="刘欣炆",
        company=company,
        organization=dept,
        position=pos,
        employment_type="FULL_TIME",
        employment_status="EMPLOYED",
        status="ACTIVE",
    )
    EmploymentAssignment.objects.create(
        person=operator_person,
        company=company,
        organization=dept,
        position=pos,
        effective_from=date(2026, 1, 1),
        status="ACTIVE",
    )
    feishu_operator = User.objects.create_user(
        username="feishu_ou_a1b2c3d4e5f6", password="x", is_superuser=False
    )
    LoginGrant.objects.create(
        user=feishu_operator,
        tenant_key="loop5-tenant",
        employee_no="MCE50000999",
        display_name="刘欣炆",
    )
    FeishuIdentity.objects.create(
        user=feishu_operator,
        app_id="loop5-tests",
        tenant_key="loop5-tenant",
        employee_no="MCE50000999",
        open_id="open-MCE50000999",
    )
    UserPersonLink.objects.create(user=feishu_operator, person=operator_person, created_by=admin)
    grant_operation(operator_person, "payroll.view_commission_ledgers", scope="all")
    grant_operation(operator_person, "payroll.manage_commission_ledgers", scope="all")

    pm_target = Person.objects.create(
        employee_no="MCE50000998",
        name="测试亏损经理",
        company=company,
        organization=dept,
        position=pos,
        employment_type="FULL_TIME",
        employment_status="EMPLOYED",
        status="ACTIVE",
    )

    # 1. 期初亏损导入与手工维护均返回真实姓名「刘欣炆」
    loss_csv = (
        "员工编号,姓名,未抵扣亏损余额,依据说明\nMCE50000998,测试亏损经理,1200.00,历史结转\n"
    ).encode("utf-8-sig")
    payroll_services.import_pm_loss_opening(
        feishu_operator,
        month="2026-10",
        filename="loss_opening.csv",
        raw_bytes=loss_csv,
        note="期初导入",
    )
    saved_entry = payroll_services.save_pm_loss_entry(
        feishu_operator,
        person_id=pm_target.pk,
        month="2026-11",
        opening_balance=Decimal("1200.00"),
        new_loss_amount=Decimal("300.00"),
        offset_amount=Decimal("0.00"),
        basis_note="11月亏损调整",
    )
    assert saved_entry["updated_by_name"] == "刘欣炆"

    losses_oct = payroll_services.list_pm_loss_entries(feishu_operator, month="2026-10")
    assert losses_oct["opening_batches"][0]["imported_by_name"] == "刘欣炆"
    assert losses_oct["items"][0]["updated_by_name"] == "刘欣炆"

    losses_nov = payroll_services.list_pm_loss_entries(feishu_operator, month="2026-11")
    assert losses_nov["items"][0]["updated_by_name"] == "刘欣炆"

    # 2. 财务提成导入与亏损提醒复核均返回真实姓名「刘欣炆」
    comm_csv = (
        "员工编号,姓名,类别,求和项:提成,备注\nMCE50000998,测试亏损经理,经理,5000.00,11月提成\n"
    ).encode("utf-8-sig")
    confirmed = payroll_services.confirm_commission_import(
        feishu_operator,
        month="2026-11",
        filename="comm_202611.csv",
        raw_bytes=comm_csv,
        note="11月导入",
    )
    assert confirmed["batch"]["imported_by_name"] == "刘欣炆"

    overview = payroll_services.commissions_overview(feishu_operator, month="2026-11")
    assert overview["active_batch"]["imported_by_name"] == "刘欣炆"
    assert overview["batches"][0]["imported_by_name"] == "刘欣炆"

    batches = payroll_services.list_commission_batches(feishu_operator, month="2026-11")
    assert batches["items"][0]["imported_by_name"] == "刘欣炆"

    results_before = payroll_services.list_commission_results(feishu_operator, month="2026-11")
    row_id = results_before["import_rows"][0]["id"]
    acked = payroll_services.acknowledge_commission_loss_alert(
        feishu_operator, row_id=row_id, note="已与财务核对无二次扣减"
    )
    assert acked["loss_alert_ack_by_name"] == "刘欣炆"

    results_after = payroll_services.list_commission_results(feishu_operator, month="2026-11")
    assert results_after["import_rows"][0]["loss_alert_ack_by_name"] == "刘欣炆"
    assert "feishu_" not in results_after["import_rows"][0]["loss_alert_ack_by_name"]
