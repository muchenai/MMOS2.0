"""只用合成证件、内存工作簿和隔离的 PostgreSQL 测试库。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from hashlib import sha256
from threading import Barrier
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections, connections
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)

from modules.hr.models import Person
from modules.iam.models import User
from modules.payroll import models as m
from modules.payroll.schemas_statutory_batches import StatutoryBatchOut
from modules.payroll.tests.test_statutory_import import chengdu, tax_file
from modules.payroll.use_cases import monthly_salary_trial as trial
from modules.payroll.use_cases import statutory_batches as service
from modules.payroll.use_cases.payroll_identity import save_person_identity
from modules.payroll.use_cases.statutory_batches_read import confirmed_deduction_context

pytestmark = pytest.mark.django_db
SALARY = date(2026, 12, 1)
DOC = "0099SYNTHETIC01"
NAME = "合成档案甲"
D = Decimal


@pytest.fixture
def setup_data(settings):
    settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS = {"test": Fernet.generate_key().decode()}
    settings.PAYROLL_IDENTITY_ACTIVE_KEY = "test"
    settings.PAYROLL_IDENTITY_LOOKUP_KEY = "synthetic-only-" * 3
    actor = User.objects.create(username="stat-test-control", is_active=True, is_superuser=True)
    cycle = m.PayrollAttendanceCycle.objects.create(
        month=SALARY, status="SEALED", sealed_at=timezone.now()
    )
    entity = m.PayrollEntity.objects.create(code="stat-fixture", name="合成核定主体")
    return actor, cycle, entity


def person(
    setup_data, *, ident=DOC, name=NAME, tax_type="WAGES_SALARIES", employer=None, sealed=True
):
    actor, cycle, entity = setup_data
    code = f"MCE-SYN-{Person.objects.count()}"
    p = Person.objects.create(employee_no=code, name=name)
    prof = m.PayrollPersonProfile.objects.create(
        person=p, payroll_entity=employer or entity, salary_line="PROJECT", tax_type=tax_type
    )
    m.PayrollProfileVersion.objects.create(
        profile=prof,
        version_no=1,
        effective_from=date(2026, 11, 1),
        change_type="INITIAL",
        payroll_entity=employer or entity,
        tax_type=tax_type,
        salary_line="PROJECT",
    )
    if sealed:
        m.PayrollAttendanceFusionRow.objects.create(
            cycle=cycle, person=p, employee_no=code, person_name=name
        )
    save_person_identity(person_id=p.pk, id_number=ident, actor=actor)
    return p


def configure(settings, entity, files, *, kind="TAX", fee="2026-12", members=None):
    cfg = {
        "version": "synthetic-v1",
        "rules": {
            "weiming_entity_id" if kind == "TAX" else "chengdu_entity_id": entity.pk,
            "chengdu_active_statuses": ["合成在缴"],
        },
        "periods": [
            {
                "kind": kind,
                "entity_id": entity.pk,
                "salary_month": "2026-12",
                "fee_month": fee,
                "source_ref": "verified-synthetic-v1",
                "source_sha256": [sha256(f.content).hexdigest() for f in files],
                "payroll_entity_ids" if kind == "TAX" else "person_ids": members
                if members is not None
                else ([entity.pk] if kind == "TAX" else []),
            }
        ],
    }
    settings.PAYROLL_STATUTORY_IMPORT_CONFIG = cfg
    return cfg


def wages(monkeypatch, people):
    monkeypatch.setattr(
        trial, "taxable_wages_for_people", lambda month, ids: {pid: people.get(pid) for pid in ids}
    )


def b1(value):
    return tax_file("B1", rows=[(NAME, DOC, value)])


def stage(setup_data, *files, key="stage-1", fee="2026-12", actor=None):
    return service.stage_statutory_batch(
        actor or setup_data[0],
        salary_month="2026-12",
        fee_month=fee,
        entity_id=setup_data[2].pk,
        files=[SimpleUploadedFile(DOC + "." + f.filename.split(".")[-1], f.content) for f in files],
        idempotency_key=key,
    )


def confirm(actor, batch, *, key="confirm-1", version=None):
    return service.confirm_statutory_batch(
        actor,
        batch["id"],
        expected_version=batch["version"] if version is None else version,
        idempotency_key=key,
    )


def review(actor, batch, row, decision, *, pid=None, key="review-1", reason="根据合成备案逐项核对"):
    return service.review_statutory_row(
        actor,
        batch["id"],
        row_id=row["id"],
        expected_version=batch["version"],
        decision=decision,
        person_id=pid,
        reason=reason,
        idempotency_key=key,
    )


def post_synthetic_b1(settings, p, entity, amount, *, fee="2026-12"):
    """给其他工资闭环提供真实预检、财务确认的合成原件。"""
    from modules.payroll.use_cases.payroll_identity import decrypt_id_number

    operator, _ = User.objects.get_or_create(
        username="synthetic-tax-fixture", defaults={"is_superuser": True}
    )
    if not settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS:
        settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS = {"test": Fernet.generate_key().decode()}
        settings.PAYROLL_IDENTITY_ACTIVE_KEY = "test"
        settings.PAYROLL_IDENTITY_LOOKUP_KEY = Fernet.generate_key().decode()
    ident = m.PayrollPersonIdentity.objects.filter(person=p).first()
    if not ident:
        ident = save_person_identity(person_id=p.pk, id_number="SYNTHETICDOC001", actor=operator)
    source = tax_file("B1", rows=[(p.name, decrypt_id_number(ident), str(amount))])
    configure(settings, entity, [source], fee=fee)
    batch = stage((operator, None, entity), source, key=uuid4(), fee=fee)
    assert batch["can_confirm"], batch["issues"]
    return confirm(operator, batch, key=uuid4())


def test_single_source_posted_once_real_trial_projection_and_idempotency(setup_data, settings):
    actor, _, entity = setup_data
    p, source = person(setup_data), b1("-7.21")
    configure(settings, entity, [source])
    batch = stage(setup_data, source)
    assert StatutoryBatchOut.model_validate(batch).can_confirm
    assert batch["rows"][0]["person_id"] == p.pk
    assert batch["totals"] == {"tax": "-7.21", "personal_fund": None, "employer_fund": None}
    assert DOC not in str(batch) and NAME not in str(batch)
    assert service.confirmed_deductions_for_people(SALARY, [p.pk]) == {}
    assert m.MonthlyPayrollDraft.objects.get().revision == 0
    assert stage(setup_data, source) == batch
    assert stage(setup_data, source, key="same-source-new-key")["id"] == batch["id"]
    with pytest.raises(HttpError, match="幂等键"):
        stage(setup_data, b1(4))
    with pytest.raises(HttpError, match="版本"):
        confirm(actor, batch, version=2)
    done = confirm(actor, batch)
    assert done["status"] == "CONFIRMED" and not done["can_confirm"]
    assert confirm(actor, batch) == done
    assert m.MonthlyPayrollDraft.objects.get().revision == 1
    assert service.confirmed_deductions_for_people("2026-12", [p.pk]) == {p.pk: {"AV": D("-7.21")}}
    proof = confirmed_deduction_context(SALARY, [p.pk])[p.pk]
    assert proof["values"] == {"AV": D("-7.21")} and not proof["labor_wages"]
    assert proof["refs"] == {
        "tax": f"{done['id']}@{done['version']}:2026-12",
        "tax_fee_month": "2026-12",
    }
    assert proof["whole_tax"]["by_part"] == {(entity.pk, "工资薪金"): D("-7.21")}
    assert service.confirmed_deductions_for_people("2027-01", [p.pk]) == {}
    result = trial.monthly_salary_trial(actor, month="2026-12")
    row = next(r for r in result["items"] if r["person_id"] == p.pk)
    assert D(row["columns"]["AV"]) == D("-7.21") and row["columns"]["AZ"] is None
    assert service.list_statutory_batches(actor, salary_month=SALARY)["items"][0]["row_count"] == 1
    assert service.list_statutory_batches(actor, salary_month="2027-01")["count"] == 0
    assert not any(
        DOC in str(log.detail_json)
        or NAME in str(log.detail_json)
        or "-7.21" in str(log.detail_json)
        for log in m.PayrollSensitiveAuditLog.objects.all()
    )


def test_multiple_files_require_individual_merge_with_pre_clear_audit(
    setup_data, settings, monkeypatch
):
    actor, _, entity = setup_data
    p = person(setup_data)
    wages(monkeypatch, {})
    a, b = b1("12.00"), b1("-2.75")
    configure(settings, entity, [a, b])
    batch = stage(setup_data, a, b)
    assert [r["allowed_decisions"] for r in batch["rows"]] == [
        ["MERGE_TAX_SLIPS", "VERIFY_TAX_SLIPS"]
    ] * 2
    with pytest.raises(HttpError, match="导入前请先处理以下问题"):
        confirm(actor, batch)
    row0, row1 = batch["rows"]
    reason = "受控依据中含不应出现在日志的合成证件：" + DOC
    newer = review(actor, batch, row0, "MERGE_TAX_SLIPS", reason=reason)
    assert not newer["can_confirm"] and newer["rows"][0]["allowed_decisions"] == []
    assert review(actor, batch, row0, "MERGE_TAX_SLIPS", reason=reason) == newer
    with pytest.raises(HttpError, match="版本"):
        review(actor, batch, row1, "MERGE_TAX_SLIPS", key="stale")
    last = review(actor, newer, row1, "MERGE_TAX_SLIPS", key="review-2")
    assert last["can_confirm"] and last["totals"]["tax"] == "9.25"
    logs = list(m.PayrollSensitiveAuditLog.objects.filter(action="STATUTORY_MERGE_TAX_SLIPS"))
    assert len(logs) == 2
    first = next(log for log in logs if log.detail_json["row_id"] == row0["id"])
    assert first.detail_json["before_issue"] == "multiple_tax_slips"
    assert all(DOC not in str(log.detail_json) + log.reason for log in logs)
    op = m.PayrollStatutoryRequest.objects.get(pk=first.detail_json["request_id"])
    assert DOC not in op.reason_ciphertext
    assert (
        Fernet(settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS[op.reason_key_version])
        .decrypt(op.reason_ciphertext)
        .decode()
        == reason
    )
    confirm(actor, last)
    assert service.confirmed_deductions_for_people(SALARY, [p.pk])[p.pk] == {"AV": D("9.25")}


def test_ambiguous_labor_only_live_original_candidate_with_equal_au(
    setup_data, settings, monkeypatch
):
    actor, _, entity = setup_data
    right = person(setup_data, tax_type="NON_CONTINUOUS_LABOR")
    wrong = person(setup_data, tax_type="NON_CONTINUOUS_LABOR", ident="SYNTHETIC02")
    outside = person(setup_data, tax_type="NON_CONTINUOUS_LABOR", ident="SYNTHETIC03", sealed=False)
    au = {right.pk: D("120.01"), wrong.pk: D("120.00"), outside.pk: D("120.01")}
    wages(monkeypatch, au)
    f = tax_file("B2", rows=[(NAME, "120.01", "1.09")])
    configure(settings, entity, [f])
    batch = stage(setup_data, f)
    row = batch["rows"][0]
    assert row["issue"] == "ambiguous_person" and row["allowed_decisions"] == ["SELECT_CANDIDATE"]
    assert {h["person_id"]: h["selectable"] for h in row["candidates"]} == {
        right.pk: True,
        wrong.pk: False,
    }
    for invalid in (wrong, outside):
        with pytest.raises(HttpError, match="首次检查时匹配到的劳务人员"):
            review(actor, batch, row, "SELECT_CANDIDATE", pid=invalid.pk)
    newer = review(actor, batch, row, "SELECT_CANDIDATE", pid=right.pk)
    assert newer["can_confirm"]
    au[right.pk] = D("119.99")
    with pytest.raises(HttpError, match="roster_or_au_changed"):
        confirm(actor, newer)
    assert not service.get_statutory_batch(actor, batch["id"])["can_confirm"]
    assert not m.PayrollStatutoryPosting.objects.exists()


@pytest.mark.parametrize("old_type", ["LABOR_REMUNERATION", "INTERN_STIPEND"])
def test_old_tax_labels_are_never_inferred(setup_data, settings, monkeypatch, old_type):
    actor, _, entity = setup_data
    p = person(setup_data, tax_type=old_type)
    wages(monkeypatch, {p.pk: D(25)})
    f = tax_file("B3", rows=[(NAME, 25, 0)])
    configure(settings, entity, [f])
    batch = stage(setup_data, f)
    assert batch["rows"][0]["issue"] == "tax_type_unconfirmed"
    assert not batch["rows"][0]["allowed_decisions"]
    with pytest.raises(HttpError):
        confirm(actor, batch)


@pytest.mark.parametrize("status, expected", [("合成在缴", D("5.01")), ("封存", D("0.00"))])
def test_fund_uses_exact_fee_month_and_independent_roster_not_salary_entity(
    setup_data, settings, monkeypatch, status, expected
):
    actor, _, fund_entity = setup_data
    pay_entity = m.PayrollEntity.objects.create(code="other-pay", name="另一合成发薪主体")
    p = person(setup_data, employer=pay_entity)
    wages(monkeypatch, {})
    f = chengdu(month="2027-01", doc=DOC, name=NAME, status=status)
    cfg = configure(settings, fund_entity, [f], kind="FUND", fee="2027-01", members=[])
    blocked = stage(setup_data, f, fee="2027-01")
    assert "fund_roster_unconfirmed" in blocked["issues"]
    with pytest.raises(HttpError):
        confirm(actor, blocked)
    cfg["periods"][0]["person_ids"] = [p.pk]
    new = stage(setup_data, f, fee="2027-01", key="restage-with-authority")
    assert new["can_confirm"] and new["rows"][0]["sealed"] == (status == "封存")
    assert not service.get_statutory_batch(actor, blocked["id"])["can_confirm"]
    confirm(actor, new)
    assert service.confirmed_deductions_for_people("2027-01", [p.pk]) == {}
    assert service.confirmed_deductions_for_people("2026-12", [p.pk]) == {p.pk: {"AZ": expected}}
    assert m.PayrollStatutoryPosting.objects.get().employer == (
        0 if status == "封存" else D("45.02")
    )


@pytest.mark.parametrize(
    "change", ["source", "scope", "version", "document", "sealed_name", "entity"]
)
def test_confirmation_rechecks_identity_config_or_seal(setup_data, settings, monkeypatch, change):
    actor, cycle, entity = setup_data
    p, f = person(setup_data), b1(6)
    wages(monkeypatch, {})
    cfg = configure(settings, entity, [f])
    batch = stage(setup_data, f)
    assert batch["can_confirm"]
    if change == "source":
        cfg["periods"][0]["source_sha256"] = []
    elif change == "scope":
        cfg["periods"][0]["payroll_entity_ids"] = []
    elif change == "version":
        m.PayrollAttendanceCycle.objects.filter(pk=cycle.pk).update(version=2)
    elif change == "document":
        save_person_identity(person_id=p.pk, id_number="OTHERSYNTHETIC11", actor=actor)
    elif change == "sealed_name":
        m.PayrollAttendanceFusionRow.objects.filter(cycle=cycle, person=p).update(
            person_name="另一个合成人员"
        )
    else:
        m.PayrollEntity.objects.filter(pk=entity.pk).update(is_enabled=False)
    with pytest.raises(HttpError, match="请重新上传检查"):
        confirm(actor, batch)
    assert not service.get_statutory_batch(actor, batch["id"])["can_confirm"]
    assert service.confirmed_deductions_for_people(SALARY, [p.pk]) == {}
    assert not m.PayrollStatutoryFile.objects.filter(claimed=True).exists()


@pytest.mark.parametrize("fee", ["2026-11", "2027-03"])
def test_authority_cannot_map_reverse_month_or_three_months_ahead(
    setup_data, settings, monkeypatch, fee
):
    actor, _, entity = setup_data
    p, f = person(setup_data), b1(12)
    wages(monkeypatch, {})
    configure(settings, entity, [f], fee=fee)
    batch = stage(setup_data, f, fee=fee)
    assert "import_configuration_invalid" in batch["issues"] and not batch["can_confirm"]
    with pytest.raises(HttpError, match="import_configuration_invalid"):
        confirm(actor, batch)
    assert service.confirmed_deductions_for_people(SALARY, [p.pk]) == {}


def test_reuploads_blocked_by_file_and_monthly_person_not_by_filename(
    setup_data, settings, monkeypatch
):
    actor, _, entity = setup_data
    p = person(setup_data)
    wages(monkeypatch, {})
    a, b = b1(8), b1(11)
    configure(settings, entity, [a, b])
    first, other = stage(setup_data, a), stage(setup_data, b, key="other")
    confirm(actor, first)
    duplicate = stage(setup_data, a, key="reupload")
    assert duplicate["files"][0]["issue"] == "file_already_confirmed"
    assert (
        service.get_statutory_batch(actor, other["id"])["rows"][0]["issue"]
        == "deduction_already_confirmed"
    )
    for blocked in (duplicate, other):
        with pytest.raises(HttpError, match="导入前请先处理以下问题"):
            confirm(actor, blocked, key="not-posted")
    assert service.confirmed_deductions_for_people(SALARY, [p.pk]) == {p.pk: {"AV": D(8)}}
    assert m.MonthlyPayrollDraft.objects.get().revision == 1


def test_whole_transaction_rollback_on_audit_failure_and_locked_draft(
    setup_data, settings, monkeypatch
):
    actor, _, entity = setup_data
    p, f = person(setup_data), b1(5)
    wages(monkeypatch, {})
    configure(settings, entity, [f])
    batch = stage(setup_data, f)

    def fail(**kwargs):
        raise RuntimeError("合成审计失败")

    monkeypatch.setattr(service, "record_payroll_sensitive_audit", fail)
    with pytest.raises(RuntimeError, match="合成审计失败"):
        confirm(actor, batch)
    assert m.PayrollStatutoryBatch.objects.get().status == "REVIEW"
    assert not m.PayrollStatutoryFile.objects.filter(claimed=True).exists()
    assert m.PayrollStatutoryRequest.objects.count() == 1
    assert service.confirmed_deductions_for_people(SALARY, [p.pk]) == {}
    assert m.MonthlyPayrollDraft.objects.get().revision == 0
    m.MonthlyPayrollDraft.objects.update(state="LOCKED")
    assert "salary_month_locked" in service.get_statutory_batch(actor, batch["id"])["issues"]
    with pytest.raises(HttpError, match="本月工资已归档"):
        confirm(actor, batch)
    with pytest.raises(HttpError, match="本月工资已归档"):
        stage(setup_data, f, key="after-lock")


def test_granular_finance_permissions_are_distinct_and_scope_is_all(
    setup_data, settings, monkeypatch
):
    _, _, entity = setup_data
    person(setup_data)
    wages(monkeypatch, {})
    f = b1(0)
    configure(settings, entity, [f])
    activate_granular_permissions()
    users = []
    for name, perm, scope in [
        ("stat-manage", service.MANAGE, "all"),
        ("stat-confirm", service.CONFIRM, "all"),
        ("stat-trial", None, "all"),
        ("stat-limited", service.MANAGE, "self"),
    ]:
        u, p = create_ready_actor(settings, suffix=name)
        attach_company_fixture(p)
        grant_operation(p, "payroll.view_monthly_salary_trial", scope="all")
        if perm:
            grant_operation(p, perm, scope=scope)
        users.append(u)
    manage, approver, trial_only, limited = users
    batch = stage(setup_data, f, actor=manage)
    assert batch["issues"] == [] and not batch["can_confirm"]
    assert service.get_statutory_batch(approver, batch["id"])["can_confirm"]
    with pytest.raises(PermissionDenied):
        confirm(manage, batch)
    for u in (approver, trial_only, limited):
        with pytest.raises(PermissionDenied):
            stage(setup_data, f, actor=u)
    for u in (trial_only, limited):
        with pytest.raises(PermissionDenied):
            service.get_statutory_batch(u, batch["id"])
        with pytest.raises(PermissionDenied):
            service.list_statutory_batches(u, salary_month=SALARY)
    assert confirm(approver, batch)["status"] == "CONFIRMED"


def test_unverified_source_and_blocked_row_never_partially_post(setup_data, settings, monkeypatch):
    actor, cycle, entity = setup_data
    p = person(setup_data)
    wages(monkeypatch, {})
    good = b1(12)
    bad = tax_file("B1", rows=[(NAME, "0088UNVERIFIED00", 41)])
    cfg = configure(settings, entity, [good, bad])
    batch = stage(setup_data, good, bad)
    assert batch["rows"][0]["issue"] is None and batch["rows"][1]["issue"] == "person_not_found"
    assert batch["rows"][1]["allowed_decisions"] == []
    with pytest.raises(HttpError):
        review(actor, batch, batch["rows"][1], "SELECT_CANDIDATE", pid=p.pk)
    with pytest.raises(HttpError, match="person_not_found"):
        confirm(actor, batch)
    assert service.confirmed_deductions_for_people(SALARY, [p.pk]) == {}
    cfg["periods"][0]["source_sha256"] = []
    unauthenticated_file = stage(setup_data, good, key="no-source-manifest")
    assert "source_attribution_unconfirmed" in unauthenticated_file["issues"]
    assert unauthenticated_file["rows"][0]["person_id"] == p.pk
    assert not unauthenticated_file["can_confirm"]
    m.PayrollAttendanceCycle.objects.filter(pk=cycle.pk).update(status="COLLECTING", sealed_at=None)
    with pytest.raises(HttpError, match="封口"):
        stage(setup_data, good, key="cycle-not-sealed")
    assert m.PayrollStatutoryBatch.objects.count() == 2


@pytest.mark.parametrize("duplicate_doc", [False, True])
def test_labor_identity_conflicts_do_not_bind_by_unique_wage(
    setup_data, settings, monkeypatch, duplicate_doc
):
    actor, _, entity = setup_data
    p = person(setup_data, tax_type="CONTINUOUS_LABOR")
    other = person(
        setup_data, tax_type="CONTINUOUS_LABOR", ident=DOC if duplicate_doc else "SYNTHETICSECOND2"
    )
    if not duplicate_doc:
        m.PayrollProfileVersion.objects.filter(profile__person_id=other.pk).update(
            effective_from=date(2027, 1, 1)
        )
    wages(monkeypatch, {p.pk: D(25), other.pk: D(14)})
    f = tax_file("B3", rows=[(NAME, 25, 2)])
    configure(settings, entity, [f])
    batch = stage(setup_data, f)
    row = batch["rows"][0]
    assert row["issue"] == ("ambiguous_person" if duplicate_doc else "tax_type_unconfirmed")
    assert row["allowed_decisions"] == [] and not any(h["selectable"] for h in row["candidates"])
    with pytest.raises(HttpError):
        review(actor, batch, row, "SELECT_CANDIDATE", pid=p.pk)


@pytest.mark.parametrize(
    "template,tax_type", [("B2", "NON_CONTINUOUS_LABOR"), ("B3", "CONTINUOUS_LABOR")]
)
def test_labor_context_only_returns_confirmed_source_pay_for_original_person_and_month(
    setup_data, settings, monkeypatch, template, tax_type
):
    actor, _, entity = setup_data
    p = person(setup_data, tax_type=tax_type)
    other = person(setup_data, ident="OTHERPERSONQ9", name="合成档案乙", tax_type=tax_type)
    au = {p.pk: D("78.21"), other.pk: D("12.34")}
    wages(monkeypatch, au)
    first = tax_file(template, rows=[(NAME, "78.21", "4.55"), (other.name, "12.34", "0.11")])
    second = tax_file(template, rows=[(NAME, "78.21", "-0.02")])
    configure(settings, entity, [first, second])
    batch = stage(setup_data, first, second)
    for r in batch["rows"]:
        if r["person_id"] == p.pk:
            batch = review(actor, batch, r, "MERGE_TAX_SLIPS", key=f"merge-{r['id']}")
    assert confirmed_deduction_context(SALARY, [p.pk, other.pk]) == {}
    done = confirm(actor, batch)
    au[p.pk] = D("79.31")  # 已入账原件不能随当前 AU 变动而被覆写。
    ctx = confirmed_deduction_context(SALARY, [p.pk, other.pk])
    assert ctx[p.pk]["values"] == {} and ctx[p.pk]["whole_tax"]["issue"]
    assert ctx[p.pk]["refs"]["tax"] == f"{done['id']}@{done['version']}:2026-12"
    assert ctx[p.pk]["labor_wages"] == {D("78.21")}
    assert m.PayrollWholeTaxRevision.objects.get(posting__person=p).personal == D("4.53")
    assert ctx[other.pk]["labor_wages"] == {D("12.34")}
    assert confirmed_deduction_context("2027-01", [p.pk]) == {}


@pytest.mark.django_db(transaction=True)
def test_two_simultaneous_confirmations_only_one_person_claim(setup_data, settings, monkeypatch):
    actor, _, entity = setup_data
    p = person(setup_data)
    wages(monkeypatch, {})
    a, b = b1(10), b1(20)
    configure(settings, entity, [a, b])
    batches = [stage(setup_data, a), stage(setup_data, b, key="b")]
    barrier = Barrier(2, timeout=20)

    def worker(batch):
        close_old_connections()
        try:
            barrier.wait()
            return confirm(actor, batch, key=f"c{batch['id']}")["status"]
        except HttpError as exc:
            return exc.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        result = list(pool.map(worker, batches))
    assert set(result) == {"CONFIRMED", 409}
    assert m.PayrollStatutoryPosting.objects.filter(person=p).count() == 1
    assert m.MonthlyPayrollDraft.objects.get().revision == 1
