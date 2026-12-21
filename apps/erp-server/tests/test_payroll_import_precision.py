import hashlib
from datetime import date
from decimal import Decimal

import pytest
from django.test import override_settings
from ninja.errors import HttpError
from tests.test_payroll_phase1_loop3 import (
    _encryption_settings,
    _ensure_company_and_calendar,
    _grant_loop3_hr,
    _make_person,
    _ready_actor,
)
from tests.test_payroll_phase1_loop4 import VALID_ID_1, VALID_ID_2, _build_xlsx
from tests.test_payroll_phase1_loop4 import identity_keys as identity_keys
from tests.test_payroll_phase1_loop4 import loop4_env as loop4_env
from tests.test_payroll_phase1_loop5 import _create_person, _make_xlsx, _setup_actors_and_company

from modules.payroll import models as m
from modules.payroll import services
from modules.payroll.use_cases.import_numbers import import_decimal

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("￥1,234.50000", "1234.5"),
        ("1，234", "1234"),
        ("1,23,456", None),
        ("12，34", None),
        ("1¥23", None),
        ("1.000000001", None),
        ("0.00000001", "0.00000001"),
    ],
)
def test_import_amount_format(value, expected):
    assert import_decimal(value) == (Decimal(expected) if expected else None)


def test_commission_rejects_malformed_grouping_and_sums_before_rounding(settings):
    *_, manager = _setup_actors_and_company(settings)
    first = _create_person("MCE50000101", "合成经理甲")
    second = _create_person("MCE50000102", "合成经理乙")

    def sheet(amount):
        return _make_xlsx(
            {
                "汇总": [
                    ["员工编号", "姓名", "人员类别", "财务实得提成", "备注"],
                    [first.employee_no, first.name, "项目经理", amount, ""],
                    [second.employee_no, second.name, "项目经理", "100.005", ""],
                ]
            }
        )

    args = dict(month="2026-11", filename="comm.xlsx", raw_bytes=sheet("12,34"))
    assert not services.preview_commission_import(manager, **args)["can_confirm"]
    assert not m.PayrollCommissionImportRow.objects.exists()
    args["raw_bytes"] = sheet("100.005")
    assert services.preview_commission_import(manager, **args)["total_commission"] == "200.01"
    assert (
        services.confirm_commission_import(manager, **args)["batch"]["total_commission"] == "200.01"
    )
    assert (
        m.PayrollCommissionImportRow.objects.filter(finance_commission=Decimal("100.005")).count()
        == 2
    )


def test_social_amount_precision_is_preserved_through_reconciliation(loop4_env):
    user = loop4_env["manager"]

    def sheet(amount):
        return _build_xlsx(
            [
                ["姓名", "证件类型", "证件号码", "缴费工资", "缴费基数", "费率", "应缴费额"],
                [loop4_env["emp_a"].name, "居民身份证", VALID_ID_1, 5000, 5000, "8%", amount],
                [loop4_env["emp_b"].name, "居民身份证", VALID_ID_2, 5000, 5000, "8%", "400.005"],
            ]
        )

    filename = "2026-11——养老（个人）.xlsx"
    args = dict(
        payroll_entity_id=loop4_env["entity_cq"].pk,
        default_month="2026-11",
        files=[(filename, sheet("4,00"))],
    )
    assert not services.preview_social_payment_import(user, **args)["can_confirm"]
    assert not m.PayrollSocialPaymentDetail.objects.exists()
    args["files"] = [(filename, sheet("400.005"))]
    assert services.preview_social_payment_import(user, **args)["personal_total"] == "800.01"
    services.confirm_social_payment_import(user, **args)
    assert m.PayrollSocialImportBatch.objects.get().personal_total == Decimal("800.01")
    assert (
        m.PayrollSocialPaymentDetail.objects.filter(payable_amount=Decimal("400.005")).count() == 2
    )
    assert (
        services.get_social_payments_ledger(user, fee_month="2026-11")["personal_total"] == "800.01"
    )
    assert services.preview_social_payment_import(user, **args)["skipped_duplicate_rows"] == 2
    args["files"] = [(filename, sheet("400.01"))]
    assert services.preview_social_payment_import(user, **args)["new_detail_rows"] == 1

    # 模拟升级前存量，原始的 400.005 已按分保存，复用旧键时不得重复入账。
    old = m.PayrollSocialPaymentDetail.objects.get(person=loop4_env["emp_a"])
    source = (
        f"dtl|{old.payroll_entity_id}|{old.id_number_digest}|{old.insurance_type}|"
        f"{old.payer_side}|{old.period_start}|{old.period_end}|400.01"
    )
    old.dedup_hash = hashlib.sha256(source.encode()).hexdigest()
    old.payable_amount = Decimal("400.01")
    old.save(update_fields=["dedup_hash", "payable_amount"])
    assert services.preview_social_payment_import(user, **args)["skipped_duplicate_rows"] == 2
    args["files"] = [(filename, sheet("400.005"))]
    preview = services.preview_social_payment_import(user, **args)
    assert not preview["can_confirm"] and preview["error_count"] == 1
    with pytest.raises(HttpError, match="原批次"):
        services.confirm_social_payment_import(user, **args)
    assert m.PayrollSocialPaymentDetail.objects.count() == 2


def test_resigned_reimport_invalidates_reviewed_input_but_failed_import_does_not(settings):
    with override_settings(**_encryption_settings()):
        user, actor = _ready_actor(settings, "review-import")
        _grant_loop3_hr(actor)
        company = _ensure_company_and_calendar(user, 2026, 11, workdays=21)
        person = _make_person(company, "MCE35002", "合成离职员", employment_status="LEFT")
        services.create_payroll_profile(
            user,
            person_id=person.pk,
            effective_from=date(2026, 1, 1),
            payroll_entity_id=m.PayrollEntity.objects.get(code="MUCHEN").pk,
            salary_line="FUNCTIONAL",
        )

        def upload(days, hours=""):
            content = (
                "员工编号,姓名,工作日出勤天数,加班时长(小时),年假\n"
                f"{person.employee_no},{person.name},{days},{hours},0\n"
            )
            return services.import_resigned_functional_attendance(
                user, month="2026-11", filename="import.csv", raw_bytes=content.encode("utf-8-sig")
            )

        assert upload(10)["matched_count"] == 1
        preview = services.build_attendance_fusion(user, month="2026-11")
        assert upload(20, "16小时")["error_count"] == 1
        cycle = m.PayrollAttendanceCycle.objects.get(month=date(2026, 11, 1))
        assert cycle.version == preview["version"] and cycle.fusion_generated_at
        assert (
            m.PayrollFunctionalAttendanceOverride.objects.get(person=person).workday_attendance_days
            == 10
        )
        assert upload(20, "0")["matched_count"] == 1
        cycle.refresh_from_db()
        assert cycle.version > preview["version"] and not cycle.fusion_generated_at
        for version in (preview["version"], cycle.version):
            with pytest.raises(HttpError) as err:
                services.seal_attendance_cycle(user, month="2026-11", expected_version=version)
            assert err.value.status_code == 409
        fresh = services.build_attendance_fusion(user, month="2026-11")
        services.seal_attendance_cycle(user, month="2026-11", expected_version=fresh["version"])
        assert m.PayrollAttendanceFusionRow.objects.get(person=person).total_attendance_days == 20
