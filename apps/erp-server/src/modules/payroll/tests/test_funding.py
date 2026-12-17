"""只使用合成工资、档案与固化读口；测试禁止发送真实飞书通知。"""

import base64
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, transaction
from django.utils import timezone
from ninja.errors import HttpError
from openpyxl import load_workbook

from modules.annotation.models import (
    AttendanceMonth,
    AttendanceMonthChange,
    AttendanceMonthEffective,
    AttendanceMonthRow,
)
from modules.audit.models import BusinessOperation
from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import BusinessPermissionCutover, User
from modules.iam.services import business_permission_dependencies
from modules.organization.models import Organization
from modules.payroll import cli_funding as cli
from modules.payroll import funding_services as service
from modules.payroll import services
from modules.payroll.models import (
    MonthlyPayrollDraft,
    PayrollAttendanceCycle,
    PayrollAttendanceFusionRow,
    PayrollEntity,
    PayrollPersonProfile,
    PayrollProfileVersion,
    PayrollReferralBonusRecord,
    PayrollSensitiveAuditLog,
    PayrollStatutoryBatch,
    PayrollStatutoryPosting,
)
from modules.payroll.models.funding import FundingEstimate, FundingNotice
from modules.payroll.use_cases import funding_notices as notices
from modules.payroll.use_cases import funding_sources as sources
from modules.payroll.use_cases.funding_totals import ATTACH, EXPORT, GENERATE, LOCK, VIEW
from modules.payroll.use_cases.monthly_salary_inputs import SourceInputs

pytestmark = pytest.mark.django_db
MONTH = date(2026, 12, 1)
PRIOR = date(2026, 11, 1)


def grant(actor, *codes):
    for code in codes:
        for perm in (code, *business_permission_dependencies(code)):
            app, name = perm.split(".")
            actor.user_permissions.add(
                Permission.objects.get(content_type__app_label=app, codename=name)
            )


@pytest.fixture
def env(monkeypatch, settings):
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "LEGACY"})
    actor = User.objects.create(username="fund-test-operator")
    grant(actor, VIEW, GENERATE, EXPORT, ATTACH)
    entity = PayrollEntity.objects.create(code="TESTFUND", name="备资测试主体")
    p = Person.objects.create(
        name="同名样例", employee_no="MCE-FUND-1", employment_status="EMPLOYED", hire_date=MONTH
    )
    dept = Organization.objects.create(
        organization_code="FUND-ROLE",
        organization_type="DEPARTMENT",
        organization_name="合成岗位部门",
    )
    EmploymentAssignment.objects.create(
        person=p, organization=dept, effective_from=MONTH, employment_type="FULL_TIME"
    )
    from modules.integration.services import hr_approval_codes_snapshot
    from modules.payroll.use_cases.attendance_fusion import leave_coverage_digest

    code = hr_approval_codes_snapshot()["LEAVE"]
    settings.PAYROLL_CLOSE_CONFIG = {
        "periods": {
            "2026-12": {
                "feishu_leave_coverage": {
                    "state": "CONFIRMED",
                    "salary_month": "2026-12",
                    "approval_code": code,
                    "version": 1,
                    "source_ref": "fund-leave-fixture",
                    "people": {str(p.pk): leave_coverage_digest(MONTH, code, p.pk, [])},
                }
            }
        }
    }
    profile = PayrollPersonProfile.objects.create(
        person=p, payroll_entity=entity, salary_line="PROJECT"
    )
    version = PayrollProfileVersion.objects.create(
        profile=profile,
        effective_from=MONTH,
        change_type="INITIAL",
        version_no=1,
        salary_line="PROJECT",
        payroll_entity=entity,
        p_amount="2000.00",
        pm_guaranteed_performance="300.00",
        pm_guaranteed_until=date(2027, 1, 1),
    )
    row = {
        "person_id": p.pk,
        "employee_no": p.employee_no,
        "entity_id": entity.pk,
        "entity_name": entity.name,
        "columns": {
            "AU": "1010",
            "AS": "10",
            "BA": "50",
            "BB": "950",
            "AV": "5",
            "AW": "10",
            "AX": "12",
            "AY": "8",
            "AZ": "15",
        },
    }
    snapshots = {PRIOR: {"id": 37, "version": 3, "rows": [row]}}

    def locked(month, *, current_only, version=None):
        assert current_only and version is None
        return snapshots.get(month)

    monkeypatch.setattr(services, "locked_salary_snapshot", locked, raising=False)
    monkeypatch.setattr(services, "calculated_salary_snapshot", lambda month: None, raising=False)
    monkeypatch.setattr(services, "funding", service, raising=False)
    monkeypatch.setattr(
        sources,
        "payroll_calendar_dates",
        lambda s, e: ({MONTH.replace(day=i) for i in range(1, 21)}, set()),
    )
    facts = {
        p.pk: {
            "AH": Decimal("320"),
            "AI": Decimal(0),
            "AO": Decimal(0),
            "trainee_eligible": False,
            "commute_eligible": False,
        }
    }
    monkeypatch.setattr(sources, "published_people", lambda m: (set(facts), True))
    monkeypatch.setattr(
        services, "confirmed_social_for_monthly_salary", lambda **kwargs: {"state": "NOT_PUBLISHED"}
    )
    monkeypatch.setattr(
        sources,
        "confirmed_source_inputs",
        lambda m, pids: {pid: SourceInputs(values=facts.get(pid, {})) for pid in pids},
    )
    monkeypatch.setattr(
        notices.integration, "send_hr_user_notice", lambda *a, **kw: pytest.fail("禁止真实发送")
    )
    settings.PAYROLL_FORECAST_CONFIG = {}
    return SimpleNamespace(
        actor=actor, entity=entity, p=p, snapshots=snapshots, row=row, version=version, facts=facts
    )


def estimate(e, key=None):
    info = service.generate(e.actor, month=MONTH, idempotency_key=key or uuid4())
    return service.detail(e.actor, estimate_id=info["id"])


def group_for(data, entity):
    return next(g for g in data["groups"] if g["entity_id"] == entity.pk and g["scope"] == "ENTITY")


def test_unsealed_versions_baseline_incomplete_and_immutable(env):
    e = env
    key = uuid4()
    first = estimate(e, key)
    group = group_for(first, e.entity)
    assert (group["gross"], group["withheld"], group["net"]) == ("2320.00", "50.00", "2270.00")
    assert (group["prior_net"], group["change"], group["change_percent"]) == (
        "950.00",
        "1320.00",
        "138.95",
    )
    assert (
        group["sources"]["档案及工作日历满勤估算"] == group["sources"]["个税：上月同人锁账 V3"] == 1
    )
    Person.objects.create(
        name=e.p.name, employee_no="MCE-FUND-NEW", hire_date=MONTH, employment_status="EMPLOYED"
    )
    assert estimate(e, key)["id"] == first["id"]
    second = estimate(e)
    company = second["groups"][0]
    assert second["version"] == 2 and second["id"] != first["id"]
    assert (company["people"], company["ready_people"], company["net"], company["change"]) == (
        2,
        1,
        None,
        None,
    )
    assert (company["known_net"], company["known_withheld"]) == ("2270.00", "50.00")
    assert company["pending"]["公积金：无当期确认及上月同人基线"] == 1
    assert not PayrollAttendanceCycle.objects.exists() and not MonthlyPayrollDraft.objects.exists()
    assert service.detail(e.actor, estimate_id=first["id"])["groups"][0]["people"] == 1
    with pytest.raises(DatabaseError), transaction.atomic():
        FundingEstimate.objects.filter(pk=first["id"]).update(summary={})
    e.snapshots[MONTH] = {"id": 45, "version": 2, "rows": [e.row]}
    actual = service.detail(e.actor, estimate_id=first["id"])
    assert actual["locked_version"] == 2 and group_for(actual, e.entity)["variance"] == "-1320.00"
    del e.snapshots[MONTH]
    assert service.detail(e.actor, estimate_id=first["id"])["groups"][0]["actual_net"] is None


def test_submitted_then_sealed_and_ready_income(env):
    e = env
    dep = Organization.objects.create(
        organization_type="DEPARTMENT", organization_code="FUND-DEP", organization_name="测试部门"
    )
    m = AttendanceMonth.objects.create(owner_pm=e.p, month=MONTH)
    now = timezone.now()
    ch = AttendanceMonthChange.objects.create(
        month=m,
        actor=e.actor,
        submitted_at=now,
        kind="ONLINE",
        status="APPLIED",
        idempotency_key=uuid4(),
    )
    row = AttendanceMonthRow.objects.create(change=ch, ordinal=1, person=e.p, department=dep)
    AttendanceMonthEffective.objects.create(
        month=m,
        row=row,
        person=e.p,
        department=dep,
        effective_at=now,
        submitted_at=now,
        values={"attendance_days": "10", "wage_days": "100", "performance_amount": "14.50"},
    )
    PayrollReferralBonusRecord.objects.create(
        person=e.p, payout_month=MONTH, amount="12.34", dedup_key="funding-demo-bonus"
    )
    del e.facts[e.p.pk]["AH"]
    g = group_for(estimate(e), e.entity)
    assert g["sources"]["本期项目有效提交"] == 1
    assert (
        g["components"]["AA"],
        g["components"]["AF"],
        g["components"]["AH"],
        g["components"]["AJ"],
    ) == ("1000.00", "14.50", "300.00", "12.34")
    assert g["gross"] is None and g["known_gross"] == "1326.84"
    cycle = PayrollAttendanceCycle.objects.create(month=MONTH, status="SEALED", sealed_at=now)
    PayrollAttendanceFusionRow.objects.create(
        cycle=cycle,
        person=e.p,
        required_work_days=20,
        total_attendance_days=15,
        project_performance_amount=5,
    )
    g = group_for(estimate(e), e.entity)
    assert g["sources"]["封口考勤"] == 1 and (g["components"]["AA"], g["components"]["AF"]) == (
        "1500.00",
        "5.00",
    )


def test_current_confirmation_explicit_zero_and_optional_costs(env, settings, monkeypatch):
    e = env
    batch = PayrollStatutoryBatch.objects.create(
        salary_month=MONTH, fee_month=date(2027, 1, 1), entity=e.entity, staged_by=e.actor
    )
    PayrollStatutoryPosting.objects.create(
        batch=batch,
        person=e.p,
        salary_month=MONTH,
        fee_month=batch.fee_month,
        kind="FUND",
        personal="0",
        employer="45.67",
    )
    # 暂存不覆盖锁账基线；只采用已确认批次。
    assert group_for(estimate(e), e.entity)["withheld"] == "50.00"
    batch.status, batch.confirmed_by, batch.confirmed_at = "CONFIRMED", e.actor, timezone.now()
    batch.save()
    from modules.payroll.tests.test_statutory_batches import post_synthetic_b1

    cycle = PayrollAttendanceCycle.objects.create(
        month=MONTH, status="SEALED", sealed_at=timezone.now()
    )
    PayrollAttendanceFusionRow.objects.create(
        cycle=cycle,
        person=e.p,
        employee_no=e.p.employee_no,
        person_name=e.p.name,
        required_work_days=20,
        total_attendance_days=20,
        feishu_details_json={"leaves": [], "annual_leave_observed": True},
    )
    post_synthetic_b1(settings, e.p, e.entity, "-2.00", fee="2027-01")
    settings.PAYROLL_FORECAST_CONFIG = {
        "income_tax": True,
        "employer_fund": True,
        "employer_social": True,
        "employer_liability": True,
    }
    monkeypatch.setattr(
        services,
        "coverage",
        SimpleNamespace(
            confirmed_employer_liability_amounts=lambda m, ids: {e.entity.pk: Decimal(13)}
        ),
        raising=False,
    )
    g = group_for(estimate(e), e.entity)
    assert (g["withheld"], g["net"]) == ("28.00", "2292.00")
    assert g["extras"] == {
        "income_tax": "-2.00",
        "employer_fund": "45.67",
        "employer_social": None,
        "employer_liability": "13.00",
    }
    del e.snapshots[PRIOR]
    g = group_for(estimate(e), e.entity)
    assert g["withheld"] is None and g["known_withheld"] == "-2.00" and g["net"] is None


def test_approval_xlsx_digest_no_bank_file_and_no_general_payload(env, monkeypatch, settings):
    e = env
    with pytest.raises(HttpError, match="请先完成本月算薪核对"):
        service.approval_attachment(e.actor, month=MONTH)
    s = estimate(e)
    row = {
        **e.row,
        "columns": {
            **e.row["columns"],
            "E": "=合成员工",
            "BC": "DO-NOT-EXPORT-CARD",
            "BE": "DO-NOT-EXPORT-DOCUMENT",
            "BF": "DO-NOT-EXPORT-PHONE",
        },
    }
    snap = {
        "id": 4,
        "month": "2026-12",
        "version": 2,
        "revision": 8,
        "digest": "3" * 64,
        "rows": [row],
    }
    grant(e.actor, LOCK)
    settings.PAYROLL_CLOSE_CONFIG = {"lock_user_ids": [e.actor.pk]}
    monkeypatch.setattr(services, "calculated_salary_snapshot", lambda m: snap)
    ref, out = cli.cli_write(e.actor, cli.ATTACH, {"month": "2026-12"})
    assert ref == {"audit_id": out["audit_id"]} and out["digest"] == snap["digest"]
    assert cli.cli_write_result(e.actor, cli.ATTACH, ref)["content_base64"] is None
    raw = base64.b64decode(out["content_base64"], validate=True)
    assert raw.startswith(b"PK") and sha256(raw).hexdigest() == out["sha256"]
    wb = load_workbook(BytesIO(raw))
    sheet = wb["58列核对"]
    assert wb.sheetnames == [
        "封面",
        "分主体汇总",
        "与上月实发环比",
        "与备资预估偏差",
        "58列核对",
        "费款所属月",
    ]
    assert list(wb["费款所属月"].values)[0] == (
        "员工编号",
        "个税费款月",
        "五险费款月",
        "公积金费款月",
    )
    assert snap["digest"] in [r[1] for r in wb["封面"].values]
    assert sheet.max_column == 58 and sheet["E2"].data_type == "s"
    assert [sheet[x].value for x in ("AS2", "BA2", "BB2", "BC2", "BE2", "BF2")] == [
        10,
        50,
        950,
        "已隐藏",
        "已隐藏",
        "已隐藏",
    ]
    assert wb["与备资预估偏差"]["E2"].value == -1320
    assert (
        FundingNotice.objects.filter(
            recipient=e.actor, digest=snap["digest"], kind="APPROVAL"
        ).count()
        == 1
    )
    info = service.export_estimate(e.actor, estimate_id=s["id"])
    assert load_workbook(BytesIO(base64.b64decode(info["content_base64"]))).sheetnames == [
        "封面",
        "备资汇总",
        "来源及待补",
        "已就绪构成",
    ]
    assert "content_base64" not in str(
        list(
            BusinessOperation.objects.filter(action__startswith="funding.").values_list(
                "after", flat=True
            )
        )
    )
    assert PayrollSensitiveAuditLog.objects.get(pk=out["audit_id"]).export_sha256 == out["sha256"]
    with pytest.raises(DatabaseError), transaction.atomic():
        PayrollSensitiveAuditLog.objects.filter(pk=out["audit_id"]).update(export_sha256="0" * 64)
    monkeypatch.setattr(services, "calculated_salary_snapshot", lambda m: None)
    assert service.list_estimates(e.actor, month=MONTH)["notices"] == []


def test_permissions_and_replay_are_independent(env):
    e = env
    s = estimate(e)
    other = User.objects.create(username="fund-ordinary")
    for func, params in (
        (service.detail, {"estimate_id": s["id"]}),
        (service.generate, {"month": MONTH, "idempotency_key": uuid4()}),
        (service.export_estimate, {"estimate_id": s["id"]}),
        (service.approval_attachment, {"month": MONTH}),
    ):
        with pytest.raises(PermissionDenied):
            func(other, **params)
    grant(other, VIEW)
    assert service.detail(other, estimate_id=s["id"])["version"] == 1
    with pytest.raises(PermissionDenied):
        service.export_estimate(other, estimate_id=s["id"])
    ref, _ = cli.cli_write(e.actor, cli.EXPORT, {"estimate_id": s["id"]})
    e.actor.user_permissions.clear()
    with pytest.raises(PermissionDenied):
        cli.cli_write_result(e.actor, cli.EXPORT, ref)


def test_unsealed_current_eligibility_and_source_mapping(env, settings, monkeypatch):
    from modules.integration.models import FeishuPersonnelSourceSnapshot
    from modules.organization.models import Position
    from modules.payroll.models import PayrollSubsidyPolicyConfig

    e = env
    for key, standard in (("COMMUTE_SUBSIDY", 500), ("INTERNSHIP_SUBSIDY", 200)):
        PayrollSubsidyPolicyConfig.objects.update_or_create(
            policy_key=key, defaults={"monthly_amount": standard}
        )
    role = Position.objects.create(
        position_code="FUND-OFFLINE", position_name="小语种实习生（线下）"
    )
    Person.objects.filter(pk=e.p.pk).update(
        position=role, work_location="测试线下点", employment_type="STUDENT_INTERN"
    )
    EmploymentAssignment.objects.filter(person=e.p).update(
        employment_type="STUDENT_INTERN",
        position_name_snapshot=role.position_name,
        work_location_name_snapshot="测试线下点",
    )
    PayrollProfileVersion.objects.filter(pk=e.version.pk).update(
        p_unit="DAILY", p_amount=100, m_amount=500
    )
    FeishuPersonnelSourceSnapshot.objects.create(
        person=e.p,
        employee_no_snapshot=e.p.employee_no,
        state="AVAILABLE",
        last_success_at=datetime(2026, 12, 30, tzinfo=UTC),
        snapshot={"雇主责任险": "见习人员"},
    )
    e.facts[e.p.pk].pop("commute_eligible")
    e.facts[e.p.pk].pop("trainee_eligible")
    settings.PAYROLL_FORECAST_CONFIG = {"employer_social": True}
    published = {
        "state": "CONFIRMED",
        "salary_month": "2026-12",
        "version": 2,
        "source_ref": "social-test",
        "fee_month": "2027-01",
        "mapping_ref": "rule-test",
        "rows": {
            e.p.pk: {
                "employer_social": "71.56",
                "payment_details": [
                    {"detail_id": "synthetic-employer-line", "employer_social": "71.56"}
                ],
            }
        },
    }
    monkeypatch.setattr(services, "confirmed_social_for_monthly_salary", lambda **kw: published)
    g = group_for(estimate(e), e.entity)
    assert (
        g["components"]["AA"],
        g["components"]["AC"],
        g["components"]["AL"],
        g["components"]["AP"],
    ) == ("2000.00", "500.00", "500.00", "200.00")
    assert g["extras"]["employer_social"] == "71.56"
    published["fee_month"] = "2027-02"
    assert group_for(estimate(e), e.entity)["extras"]["employer_social"] is None
    assert not PayrollAttendanceCycle.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_same_key_and_distinct_versions(env):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connections

    def concurrent(keys):
        gate = Barrier(len(keys))

        def invoke(key):
            close_old_connections()
            try:
                actor = User.objects.get(pk=env.actor.pk)
                gate.wait(timeout=20)
                return service.generate(actor, month=MONTH, idempotency_key=key)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(keys)) as pool:
            return list(pool.map(invoke, keys))

    key = uuid4()
    result = concurrent([key, key])
    assert result[0]["id"] == result[1]["id"] and FundingEstimate.objects.count() == 1
    assert {r["version"] for r in concurrent([uuid4(), uuid4()])} == {2, 3}


def test_eighth_commit_delivery_retry_and_revocation(
    env, monkeypatch, django_capture_on_commit_callbacks, settings
):
    e = env
    queued = []
    sends = []
    monkeypatch.setattr(notices, "_enqueue", queued.append)
    monkeypatch.setattr(
        notices.integration,
        "send_hr_user_notice",
        lambda uid, text, *, message_key: sends.append((uid, text, message_key)) or False,
    )
    assert (
        settings.CELERY_BEAT_SCHEDULE["payroll-funding-eighth"]["schedule"]._orig_day_of_month == 8
    )
    assert service.on_eighth(today=date(2027, 1, 9)) == 0
    with django_capture_on_commit_callbacks(execute=True):
        assert service.on_eighth(today=date(2027, 1, 8)) >= 1
        assert service.on_eighth(today=date(2027, 1, 8)) == 0 and not queued
    notice = FundingNotice.objects.get(recipient=e.actor, month=MONTH)
    assert queued.count(notice.pk) == 1
    assert [service.deliver(notice.pk) for _ in range(4)] == [True, True, False, False]
    assert len(sends) == 3 and len({item[-1] for item in sends}) == 1
    notice.refresh_from_db()
    assert (notice.state, notice.attempts) == ("FAILED", 3)
    assert service.retry_own_notice(e.actor, notice.pk)["id"] == notice.pk
    e.actor.user_permissions.clear()
    assert not service.deliver(notice.pk)
    notice.refresh_from_db()
    assert notice.state == "REVOKED" and len(sends) == 3
