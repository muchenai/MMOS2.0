"""仅合成数据。递送与私有存储隔离，不读取生产账号、人员、费用或附件。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from io import BytesIO
from threading import Barrier
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections, connections
from django.http import Http404
from django.test import override_settings
from django.utils import timezone
from ninja.errors import HttpError

from modules.hr import services as hr
from modules.hr.historical_contract_schemas import HistoricalContractUpdateInput
from modules.hr.models import (
    EmploymentContract,
    PendingOnboarding,
    Person,
    PersonnelChange,
    Resignation,
)
from modules.iam.models import User
from modules.integration.models import FeishuPersonnelSourceSnapshot
from modules.organization.models import Position
from modules.payroll import coverage_services as svc
from modules.payroll import models as m
from modules.payroll.models.benefit_coverage import (
    CoverageBill,
    CoverageEvidence,
    CoverageNotice,
    CoverageOperation,
    CoverageProfile,
    CoverageTask,
)
from modules.payroll.tests import test_statutory_batches as statutory
from modules.payroll.tests.test_statutory_import import chengdu
from modules.payroll.use_cases import coverage_notices, coverage_read, coverage_tasks
from modules.payroll.use_cases.coverage_history import history
from modules.payroll.use_cases.payroll_identity import save_person_identity

pytestmark = pytest.mark.django_db
DAY = date(2026, 12, 20)
MONTH = date(2026, 12, 1)


@pytest.fixture
def env(settings, monkeypatch, tmp_path):
    actor = User.objects.create(
        username="coverage-fiction-operator", is_active=True, is_superuser=True
    )
    entity = m.PayrollEntity.objects.create(code="CV-SYN", name="合成保障主体")
    common = {
        "version": "synthetic-v1",
        "source_ref": "synthetic-controlled",
        "source_entities": {f"payroll:{entity.pk}": entity.pk},
        "change_columns": {"employee_no": "工号", "action": "类别"},
        "notifications": {"recipient_ids": [actor.pk], "max_attempts": 2, "retry_seconds": 60},
    }
    settings.PAYROLL_BENEFIT_COVERAGE_CONFIG = {
        "months": {
            "2026-12": {
                "FUND": {**common, "variance_amount": "10.00"},
                "LIABILITY": {
                    **common,
                    "cutoff_day": 19,
                    "warn_before_days": 2,
                    "billing_mode": "FIXED",
                    "monthly_premium": "17.50",
                    "refund_mode": "SAME_MONTH_ACTUAL",
                    "bill_columns": {"employee_no": "工号", "premium": "保费", "refund": "退费"},
                },
            }
        }
    }
    settings.PAYROLL_IDENTITY_ACTIVE_KEY = "test"
    settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS = {"test": Fernet.generate_key().decode()}
    settings.PAYROLL_IDENTITY_LOOKUP_KEY = "synthetic-only-not-a-production-lookup-key"
    settings.MEDIA_ROOT = tmp_path
    for mod in (coverage_tasks, coverage_read, coverage_notices):
        monkeypatch.setattr(mod, "current_day", lambda: DAY)
    from modules.payroll import coverage_tasks as celery_tasks

    monkeypatch.setattr(celery_tasks.archive, "delay", lambda *args: None)
    monkeypatch.setattr(celery_tasks.notify, "apply_async", lambda **kwargs: None)
    return actor, entity


def human(env, typ="FULL_TIME", hire=15, loc="合成线下地点", pos="实习生（线下）", trainee=False):
    _, entity = env
    n = Person.objects.count() + 1
    role, _ = Position.objects.get_or_create(
        position_code="CV-" + str(pos), defaults={"position_name": pos}
    )
    p = Person.objects.create(
        name=f"合成人员{n}",
        employee_no=f"MCE-COVER-{n}",
        employment_type=typ,
        hire_date=date(2026, 12, hire),
        employment_status="EMPLOYED",
        position=role,
        work_location=loc,
    )
    m.PayrollPersonProfile.objects.create(
        person=p, payroll_entity=entity, salary_line="PROJECT", tax_type="WAGES_SALARIES"
    )
    FeishuPersonnelSourceSnapshot.objects.create(
        person=p,
        employee_no_snapshot=p.employee_no,
        state="AVAILABLE",
        snapshot={"雇主责任险": "见习人员" if trainee else "未购买", "工作号": f"SYN-W-{n}"},
    )
    return p


def write(actor, kind, op, key=None, **fields):
    return svc.execute(actor, kind, op, idempotency_key=key or str(uuid4()), **fields)


def generate(actor, kind):
    pc = svc.precheck(actor, kind)
    write(actor, kind, "generate", preview_digest=pc["digest"])
    return pc


def submit(actor, kind, t):
    write(actor, kind, "submit", task_id=t.pk, expected_version=t.version)
    t.refresh_from_db()


def evidence(actor, kind, t, tag="new"):
    from pypdf import PdfWriter

    buffer = BytesIO()
    pdf = PdfWriter()
    pdf.add_blank_page(width=64, height=64)
    pdf.add_metadata({"/Subject": tag})
    pdf.write(buffer)
    f = SimpleUploadedFile("receipt.pdf", buffer.getvalue())
    out = write(actor, kind, "evidence", task_id=t.pk, expected_version=t.version, upload=f)
    assert svc.archive_evidence(out["object_id"])
    return out["object_id"]


def success(actor, kind, t):
    submit(actor, kind, t)
    e = evidence(actor, kind, t)
    out = write(
        actor,
        kind,
        "receipt",
        task_id=t.pk,
        expected_version=t.version,
        evidence_id=e,
        success=True,
        effective_on=DAY,
        fee_month="2026-12",
    )
    t.refresh_from_db()
    return out


def set_fund(actor, p):
    return write(
        actor,
        "FUND",
        "profile",
        profile_id=p.pk,
        expected_version=p.version,
        city="合成城市",
        account="000001000099",
        base="1000.00",
        personal_rate="2",
        employer_rate="2",
        note="合成代缴说明",
    )


def test_edit_fund_profile_preserves_omitted_note_and_allows_explicit_clear(env):
    user, _ = env
    person = human(env)
    generate(user, "FUND")
    profile = CoverageProfile.objects.get(person=person)
    set_fund(user, profile)
    params = dict(
        profile_id=profile.pk,
        city="合成城市",
        account="000001000099",
        base="2000.00",
        personal_rate="2",
        employer_rate="2",
    )
    for patch, expected in (({}, "合成代缴说明"), ({"note": ""}, "")):
        profile.refresh_from_db()
        write(user, "FUND", "profile", expected_version=profile.version, **params, **patch)
        desk = svc.workspace(user, kind="FUND", month="2026-12", person_id=person.pk)
        assert desk["profiles"][0]["note"] == expected


def test_cutoff_proven_receipt_failure_retry_and_distinct_fund_roster(env, settings, monkeypatch):
    actor, entity = env
    left, right = human(env), human(env, hire=16)
    ck = svc.precheck(actor, "FUND")
    assert [(r["batch_month"], r["round"]) for r in ck["rows"]] == [
        (MONTH, "MID_MONTH"),
        (date(2027, 1, 1), "EARLY_MONTH"),
    ]
    assert CoverageTask.objects.count() == 0
    req = dict(preview_digest=ck["digest"])
    out = write(actor, "FUND", "generate", key="same", **req)
    assert write(actor, "FUND", "generate", key="same", **req) == out
    with pytest.raises(HttpError, match="幂等键"):
        write(actor, "FUND", "generate", key="same", preview_digest="0" * 64)
    p = CoverageProfile.objects.get(person=left)
    t = p.tasks.get()
    set_fund(actor, p)
    submit(actor, "FUND", t)
    assert not history("FUND", MONTH) and p.state == "NONE"
    e = evidence(actor, "FUND", t, "failure")
    write(
        actor,
        "FUND",
        "receipt",
        task_id=t.pk,
        expected_version=t.version,
        evidence_id=e,
        success=False,
        effective_on=None,
        fee_month=None,
    )
    t.refresh_from_db()
    p.refresh_from_db()
    assert t.status == "FAILED" and p.state == "NONE"
    submit(actor, "FUND", t)
    with pytest.raises(Http404):
        write(
            actor,
            "FUND",
            "receipt",
            task_id=t.pk,
            expected_version=t.version,
            evidence_id=e,
            success=True,
            effective_on=DAY,
            fee_month="2026-12",
        )
    e = evidence(actor, "FUND", t, "success")
    write(
        actor,
        "FUND",
        "receipt",
        task_id=t.pk,
        expected_version=t.version,
        evidence_id=e,
        success=True,
        effective_on=DAY,
        fee_month="2026-12",
    )
    assert history("FUND", MONTH)[entity.pk, left.pk]["active"]
    assert not history("FUND", date(2026, 11, 1))
    assert not CoverageProfile.objects.filter(person=right, state="ACTIVE").exists()
    # 无当月考勤行也可用独立已办理档案核实公积金；不能因此获得个税归属。
    cycle = m.PayrollAttendanceCycle.objects.create(
        month=MONTH,
        status="SEALED",
        sealed_at=timezone.now(),
    )
    data = (actor, cycle, entity)
    doc = "00SYNTHETIC88"
    save_person_identity(person_id=left.pk, id_number=doc, actor=actor)
    f = chengdu(month="2026-12", doc=doc, name=left.name, status="合成在缴")
    cfg = statutory.configure(settings, entity, [f], kind="FUND", members=[])
    cfg["periods"][0]["fund_types"] = dict.fromkeys(cfg["periods"][0]["source_sha256"], "NORMAL")
    statutory.wages(monkeypatch, {})
    batch = statutory.stage(data, f)
    assert batch["can_confirm"], batch["issues"]
    cfg["periods"][0]["person_ids"] = [left.pk]
    with pytest.raises(HttpError, match="请重新上传检查"):
        statutory.confirm(actor, batch)
    cfg["periods"][0]["person_ids"] = []
    posted = statutory.confirm(actor, batch)
    assert posted["status"] == "CONFIRMED"
    desk = svc.workspace(actor, kind="FUND", month="2026-12", person_id=left.pk)
    assert (
        desk["fund_ledger"][0]["personal"] == "5.01"
        and desk["fund_ledger"][0]["employer"] == "45.02"
    )
    assert "000001000099" not in str(desk) and doc not in str(desk)


def historical_contract(person, kind, **overrides):
    return EmploymentContract.objects.create(
        details={
            "source": "hr_historical_material",
            "person_id": person.pk,
            "contract_type": kind,
            "signed_at": "2026-12-01T09:00:00+08:00",
            "terms": {"term_type": "fixed", "starts_on": "2026-12-01", "ends_on": "2027-01-31"},
            **overrides,
        }
    )


def test_former_intern_deleted_part_time_contract_and_eligible_control(env, settings):
    actor, _ = env
    settings.HR_ONBOARDING_ENABLED = True
    former, part_time, unsigned = [human(env, "FORMER_INTERN") for _ in range(3)]
    historical_contract(former, "实习生协议")
    old = historical_contract(former, "兼职劳务合同")
    historical_contract(part_time, "兼职劳务合同")
    historical_contract(unsigned, "实习生协议", signed_at=None, state="signed")
    assert not svc.precheck(actor, "LIABILITY")["rows"]

    hr.set_historical_contract_deleted(
        actor, old.pk, deleted=True, reason="重复补录", expected_revision=0
    )
    old.refresh_from_db()
    assert old.status == "ACTIVE" and old.details["ledger_deleted"] and old.details["signed_at"]
    assert hr.effective_signed_main_contract_types(
        [former.pk, part_time.pk, unsigned.pk], as_of=DAY
    ) == {
        former.pk: {"实习生协议"},
        part_time.pk: {"兼职劳务合同"},
        unsigned.pk: set(),
    }
    checked = generate(actor, "LIABILITY")
    assert [(r["person_id"], r["action"]) for r in checked["rows"]] == [(former.pk, "ADD")]
    assert {"code": "CONTRACT_UNVERIFIED", "person_id": unsigned.pk} in checked["issues"]
    hr.set_historical_contract_deleted(
        actor, old.pk, deleted=False, reason="恢复核验", expected_revision=1
    )
    assert not svc.precheck(actor, "LIABILITY")["rows"]


def test_former_intern_uses_corrected_main_agreement_on_replacement_date(env, settings):
    actor, _ = env
    settings.HR_ONBOARDING_ENABLED = True
    p = human(env, "FORMER_INTERN")
    historical_contract(
        p,
        "兼职劳务合同",
        terms={
            "term_type": "open_ended",
            "starts_on": "2026-12-01",
            "replacement_effective_on": DAY.isoformat(),
        },
    )
    historical_contract(p, "兼职劳务补充协议", contract_category="AUXILIARY")
    onboarding = PendingOnboarding.objects.create(
        person=p, details={"formal_candidate_source": "verified"}
    )
    new = historical_contract(
        p,
        "兼职劳务合同",
        source="fadada_direct",
        onboarding_id=onboarding.pk,
        task_id="synthetic-replacement",
        formal_task_completed=True,
        signed_at="2026-12-19T16:00:00Z",
    )
    onboarding.details["direct_contract_id"] = new.pk
    onboarding.save(update_fields=["details"])
    hr.update_historical_contract(
        actor,
        new.pk,
        HistoricalContractUpdateInput(
            expected_revision=0,
            contract_type="实习生协议",
            contract_form="电子",
            contract_number="",
            affiliation="",
            term_type="fixed",
            starts_on="2026-12-15",
            ends_on="2026-12-21",
            reason="按签署原件更正协议类型与期限",
        ),
        None,
    )
    new.refresh_from_db()
    assert new.details["contract_type"] == "兼职劳务合同"
    assert new.details["ledger_correction"]["contract_type"] == "实习生协议"
    assert hr.effective_signed_main_contract_types([p.pk], as_of=date(2026, 12, 19))[p.pk] == {
        "兼职劳务合同"
    }
    assert hr.effective_signed_main_contract_types([p.pk], as_of=DAY)[p.pk] == {"实习生协议"}
    assert not hr.effective_signed_main_contract_types([p.pk], as_of=date(2026, 12, 22))[p.pk]
    assert [r["person_id"] for r in generate(actor, "LIABILITY")["rows"]] == [p.pk]


def test_intern_double_check_leave_pending_transfer_rest_and_monthly_cost(env, settings):
    actor, entity = env
    enrolled = human(env, "STUDENT_INTERN")
    human(env, "STUDENT_INTERN", trainee=True)
    former = human(env, "FORMER_INTERN")
    historical_contract(former, "兼职劳务合同")
    conflict = human(env, "STUDENT_INTERN", loc="线上")
    human(env, "PART_TIME_LABOR")
    human(env)
    pc = generate(actor, "LIABILITY")
    assert [r["person_id"] for r in pc["rows"]] == [enrolled.pk]
    assert {"code": "LOCATION_CONFLICT", "person_id": conflict.pk} in pc["issues"]
    t = CoverageTask.objects.get()
    success(actor, "LIABILITY", t)
    assert not generate(actor, "LIABILITY")["rows"]  # 调配与项目状态不是 HR 生效异动来源。
    req = {
        "month": "2026-12",
        "entity_id": entity.pk,
        "declared_premium": "17.50",
        "declared_refund": "0",
    }
    f = SimpleUploadedFile(
        "bill.csv", f"工号,保费,退费\n{enrolled.employee_no},17.50,0.00\n".encode()
    )
    bill = write(actor, "LIABILITY", "bill-import", upload=f, **req)
    assert svc.confirmed_employer_liability_amounts(MONTH, [entity.pk]) == {}
    write(actor, "LIABILITY", "bill-confirm", bill_id=bill["object_id"], expected_version=1)
    assert svc.confirmed_employer_liability_amounts(MONTH, [entity.pk]) == {
        entity.pk: Decimal("17.50")
    }
    with pytest.raises(HttpError, match="归档"):
        write(actor, "LIABILITY", "bill-import", upload=f, **req)
    enrolled.employment_status = "LEFT"
    enrolled.save(update_fields=["employment_status"])
    change = PersonnelChange.objects.create(
        person=enrolled, status="APPLIED", change_type="RESIGNATION"
    )
    Resignation.objects.create(person=enrolled, change=change, last_working_date=DAY)
    pc = generate(actor, "LIABILITY")
    assert [(r["action"], r["event_on"]) for r in pc["rows"]] == [("STOP", DAY)]
    assert CoverageProfile.objects.get(person=enrolled).state == "ACTIVE"
    assert any(
        a["code"] == "LIABILITY_NOT_CANCELLED"
        for a in svc.workspace(actor, kind="LIABILITY", month="2026-12")["alerts"]
    )


def test_unauthorized_and_replay_require_independent_business_permissions(env):
    actor, _ = env
    human(env)
    generated = generate(actor, "FUND")
    op = CoverageOperation.objects.get()
    denied = User.objects.create(username="coverage-fiction-denied", is_active=True)
    with pytest.raises(PermissionDenied):
        svc.workspace(denied, kind="FUND", month="2026-12")
    with pytest.raises(PermissionDenied):
        write(denied, "FUND", "generate", preview_digest=generated["digest"])
    actor.is_superuser = False
    actor.save(update_fields=["is_superuser"])
    with pytest.raises(PermissionDenied):
        svc.result(actor, "FUND", "generate", op.pk)


def test_late_success_cannot_restore_left_and_notices_are_bounded(env, monkeypatch):
    actor, _ = env
    p = human(env, "STUDENT_INTERN")
    generate(actor, "LIABILITY")
    t = CoverageTask.objects.get()
    submit(actor, "LIABILITY", t)
    e = evidence(actor, "LIABILITY", t)
    svc.scan("LIABILITY", DAY)
    svc.scan("LIABILITY", DAY)
    n = CoverageNotice.objects.get(code="LIABILITY_UNINSURED")
    calls = []

    def delivery(user_id, text, *, message_key):
        calls.append(message_key)
        return False

    monkeypatch.setattr(coverage_notices.integration, "send_hr_user_notice", delivery)
    assert svc.deliver_notice(n.pk) == "PENDING" and svc.deliver_notice(n.pk) == "FAILED"
    assert svc.deliver_notice(n.pk) == "FAILED" and len(calls) == 2 and calls[0] == calls[1]
    p.employment_status = "LEFT"
    p.save(update_fields=["employment_status"])
    with pytest.raises(HttpError, match="过期"):
        write(
            actor,
            "LIABILITY",
            "receipt",
            task_id=t.pk,
            expected_version=t.version,
            evidence_id=e,
            success=True,
            effective_on=DAY,
            fee_month="2026-12",
        )
    assert not CoverageProfile.objects.filter(state="ACTIVE").exists()
    with (
        override_settings(PAYROLL_BENEFIT_COVERAGE_CONFIG={}),
        pytest.raises(HttpError, match="未经确认"),
    ):
        svc.precheck(actor, "LIABILITY")


@pytest.mark.django_db(transaction=True)
def test_parallel_receipts_only_advance_one_version(env):
    actor, _ = env
    p = human(env, "STUDENT_INTERN")
    generate(actor, "LIABILITY")
    t = CoverageTask.objects.get()
    submit(actor, "LIABILITY", t)
    e = evidence(actor, "LIABILITY", t)
    barrier = Barrier(2)

    def compete(i):
        close_old_connections()
        try:
            user = User.objects.get(pk=actor.pk)
            barrier.wait(timeout=8)
            write(
                user,
                "LIABILITY",
                "receipt",
                key=f"compete-{i}",
                task_id=t.pk,
                expected_version=t.version,
                evidence_id=e,
                success=True,
                effective_on=DAY,
                fee_month="2026-12",
            )
            return 200
        except HttpError as exc:
            return exc.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(compete, range(2))) == [200, 409]
    assert (
        CoverageProfile.objects.get(person=p).state == "ACTIVE"
        and CoverageEvidence.objects.filter(outcome="SUCCESS").count() == 1
    )
    assert CoverageBill.objects.count() == 0
