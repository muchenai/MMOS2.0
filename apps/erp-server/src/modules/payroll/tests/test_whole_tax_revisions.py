"""整月真实原件、非分段切点及反锁后替代事实。仅使用合成工作簿和授权夹具。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from threading import Barrier
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, close_old_connections, connections, transaction
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation
from tests.test_monthly_salary_batch2 import MONTH, START, payload
from tests.test_salary_closing import prep
from tests.test_salary_closing import prepared_case as prepared_case

from modules.hr.models import EmploymentContract
from modules.payroll import models as m
from modules.payroll import services
from modules.payroll.tests.test_statutory_batches import DOC, b1, configure, confirm, person, stage
from modules.payroll.tests.test_statutory_batches import setup_data as setup_data
from modules.payroll.tests.test_statutory_import import tax_file
from modules.payroll.use_cases.close_attribution import allocations, prepare_entity_context
from modules.payroll.use_cases.monthly_salary_trial import taxable_wages_for_people
from modules.payroll.use_cases.payroll_identity import save_person_identity
from modules.payroll.use_cases.statutory_batches_read import (
    CONFIRM,
    MANAGE,
    confirmed_deduction_context,
)
from modules.payroll.use_cases.whole_tax import CORRECT

pytest_plugins = ["tests.test_monthly_salary_trial"]
pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("change", ["class", "document", "owner", "fee", "withdraw", "basis"])
def test_whole_b1_requires_current_identity_class_scope_and_original(setup_data, settings, change):
    actor, _, owner = setup_data
    employee, source = person(setup_data), b1(100)
    manifest = configure(settings, owner, [source])["periods"][0]
    done = confirm(actor, stage(setup_data, source))
    origin = m.PayrollWholeTaxRevision.objects.get()
    assert origin.tax_type == "工资薪金" and origin.personal == 100
    assert (
        origin.document_digest
        == m.PayrollPersonIdentity.objects.get(person=employee).id_number_digest
    )
    version = m.PayrollProfileVersion.objects.get(profile__person=employee)
    if change == "class":
        version.tax_type = "NON_CONTINUOUS_LABOR"
        version.save(update_fields=["tax_type"])
    elif change == "document":
        save_person_identity(person_id=employee.pk, id_number="OTHER" + DOC[-4:], actor=actor)
    elif change == "owner":
        other = m.PayrollEntity.objects.create(code="new-tax-owner", name="合成另一主体")
        version.payroll_entity = other
        version.save(update_fields=["payroll_entity"])
    elif change == "fee":
        manifest["fee_month"] = "2027-01"
    elif change == "withdraw":
        manifest["source_sha256"].clear()
    else:
        manifest["source_ref"] = "new-synthetic-authority"
    proof = confirmed_deduction_context(START, [employee.pk])[employee.pk]
    assert "AV" not in proof["values"] and not proof["whole_tax"]["by_part"]
    assert proof["whole_tax"]["issue"] and proof["refs"]["tax"].startswith(f"{done['id']}@")
    assert services.monthly_salary_trial(actor, month=MONTH)["items"][0]["columns"]["AV"] is None
    assert m.PayrollStatutoryPosting.objects.get().personal == 100


def _transfer_employee(setup_data, change, *, gap=False):
    employee = person(setup_data)
    new = m.PayrollEntity.objects.create(code="declared-cutoff", name="合成切点主体")
    first = m.PayrollProfileVersion.objects.get(profile__person=employee)
    first.effective_to = change - timedelta(days=2 if gap else 1)
    first.save(update_fields=["effective_to"])
    m.PayrollProfileVersion.objects.create(
        profile=first.profile,
        payroll_entity=new,
        version_no=2,
        effective_from=change,
        salary_line="PROJECT",
        tax_type="WAGES_SALARIES",
        change_type="TRANSFER",
    )
    return employee, new


@pytest.mark.parametrize("switch", ["MONTH_END", "NEW_ENTITY", "PAY_DATE"])
@pytest.mark.parametrize("gap", [False, True])
def test_whole_roster_and_formal_tax_use_the_same_anchor(setup_data, settings, switch, gap):
    actor, cycle, old = setup_data
    change = date(2027, 1, 5) if switch == "PAY_DATE" else date(2026, 12, 16)
    employee, new = _transfer_employee(setup_data, change, gap=gap)
    settings.PAYROLL_CLOSE_CONFIG = {
        "periods": {
            MONTH: {
                "source_ref": "verified-cutoff",
                "cost_basis": "TAXABLE_PLUS_EMPLOYER",
                "bank": {"basis": "PAYROLL_PROFILE", "switch": "MONTH_END"},
                "tax": {"basis": "PAYROLL_PROFILE", "switch": switch},
                "pay_date": "2027-01-08",
            }
        }
    }
    source = b1(100)
    configure(
        settings, new, [source], members=[old.pk, new.pk] if switch == "NEW_ENTITY" else [new.pk]
    )
    batch = stage((actor, cycle, new), source)
    ctx = prepare_entity_context(START, [employee.pk])
    cols = {
        "AU": "7000",
        "AV": "100",
        "AS": "0",
        "AW": "0",
        "AX": "0",
        "AY": "0",
        "AZ": "0",
        "J": "工资薪金",
    }
    if gap:
        assert not batch["can_confirm"]
        with pytest.raises(HttpError):
            allocations({"columns": cols}, employee, START, ctx)
        return
    assert batch["can_confirm"]
    confirm(actor, batch)
    proof = confirmed_deduction_context(START, [employee.pk])[employee.pk]
    row = {
        "columns": cols,
        "source_refs": proof["refs"],
        "actual_tax_by_part": proof["whole_tax"]["by_part"],
    }
    (actual,) = allocations(row, employee, START, ctx)["TAX"]
    assert (actual["entity_id"], actual["tax_type"], actual["columns"]["AV"]) == (
        new.pk,
        "工资薪金",
        "100.00",
    )


@pytest.mark.parametrize(
    ("bank_switch", "tax_switch", "pay_date", "contract", "bank_owner", "tax_owner"),
    [
        ("NEW_ENTITY", "PAY_DATE", "2027-01-08", "old", "old", "new"),
        ("NEW_ENTITY", "PAY_DATE", "2027-01-08", None, "old", "new"),
        ("NEW_ENTITY", "PAY_DATE", "2027-01-04", "old", "old", "old"),
        ("NEW_ENTITY", "PAY_DATE", "2027-01-08", "third", "third", "new"),
        # 次月新合同不改变本工资月的发薪主体，即使旧配置给 bank 指定 PAY_DATE。
        ("PAY_DATE", "NEW_ENTITY", "2027-01-08", "old", "old", "old"),
    ],
)
def test_bank_and_tax_use_independent_profile_cutoffs(
    setup_data, settings, bank_switch, tax_switch, pay_date, contract, bank_owner, tax_owner
):
    _, _, old = setup_data
    employee, new = _transfer_employee(setup_data, date(2027, 1, 5))
    owners = {"old": old, "new": new}
    if contract == "third":
        owners["third"] = m.PayrollEntity.objects.create(code="third", name="合成主合同主体")
    if contract:
        EmploymentContract.objects.create(
            status="ACTIVE",
            details={
                "person_id": employee.pk,
                "contract_category": "MAIN",
                "contract_type": "劳动合同",
                "state": "signed",
                "signed_at": "2026-12-15T10:00:00+08:00",
                "signing_company": owners[contract].name,
                "terms": {"starts_on": "2026-12-15"},
            },
        )
    settings.PAYROLL_CLOSE_CONFIG = {
        "periods": {
            MONTH: {
                "bank": {"basis": "PAYROLL_PROFILE", "switch": bank_switch},
                "tax": {"basis": "PAYROLL_PROFILE", "switch": tax_switch},
                "pay_date": pay_date,
            }
        }
    }
    ctx = prepare_entity_context(START, [employee.pk])
    if contract:
        assert ctx[-1][employee.pk]["company_name"] == owners[contract].name
    row = {
        "columns": dict(AU="7000", AS="0", AV="100", AW="0", AX="0", AY="0", AZ="0", J="工资薪金"),
        "actual_tax_by_part": {(owners[tax_owner].pk, "工资薪金"): Decimal(100)},
    }
    result = allocations(row, employee, START, ctx)
    (bank,) = result["BANK"]
    (tax,) = result["TAX"]
    assert (bank["entity_id"], bank["columns"]["BB"]) == (owners[bank_owner].pk, "6900.00")
    assert (tax["entity_id"], tax["columns"]["AV"]) == (owners[tax_owner].pk, "100.00")
    if tax_switch == "NEW_ENTITY":
        row["actual_tax_by_part"] = {(new.pk, "工资薪金"): Decimal(100)}
        with pytest.raises(HttpError, match="报税主体或税类"):
            allocations(row, employee, START, ctx)


@pytest.mark.parametrize("change", ["class", "document"])
def test_source_change_after_prepare_blocks_lock_and_reprepare(prepared_case, change):
    user, employee, _, approvals = prepared_case
    args = prep(user)
    approvals["synthetic-lock"] = {"digest": args["digest"]}
    if change == "class":
        m.PayrollProfileVersion.objects.filter(profile__person=employee).update(
            tax_type="NON_CONTINUOUS_LABOR"
        )
    else:
        save_person_identity(person_id=employee.pk, id_number="SYNTHOTHER1234", actor=user)
    with pytest.raises(HttpError):
        services.close_salary_month(user, **args, approval_ref="synthetic-lock")
    with pytest.raises(HttpError):
        prep(user)
    assert not m.PayrollCloseVersion.objects.exists()


def upload(actor, owner, source, *, corrects=None):
    return services.stage_statutory_batch(
        actor,
        salary_month=MONTH,
        fee_month=MONTH,
        entity_id=owner.pk,
        files=[SimpleUploadedFile(source.filename, source.content)],
        corrects_version=corrects,
        idempotency_key=uuid4(),
    )


@pytest.fixture
def labor_reopened(prepared_case, identity, settings, request):
    user, employee, _, approvals = prepared_case
    template, tax_type = request.param
    profile = m.PayrollProfileVersion.objects.get(profile__person=employee)
    profile.tax_type = tax_type
    profile.save(update_fields=["tax_type"])
    owner = profile.payroll_entity
    grant_operation(identity[1], MANAGE)
    grant_operation(identity[1], CONFIRM)
    old_wage = taxable_wages_for_people(START, [employee.pk])[employee.pk]
    amounts = payload()["amounts"]
    amounts["AT"] = str(Decimal(amounts["AT"]) + Decimal(7000) - old_wage)
    services.save_monthly_adjustment(
        user, employee.pk, **payload(expected_version=1, amounts=amounts)
    )
    assert taxable_wages_for_people(START, [employee.pk])[employee.pk] == 7000
    old = tax_file(template, rows=[(employee.name, "7000.00", "100.00")])
    new = tax_file(template, rows=[(employee.name, "7200.00", "115.37")])
    other = tax_file(template, rows=[(employee.name, "7200.00", "116.11")])
    cfg = configure(settings, owner, [old, new, other])
    old_fp = sha256(old.content).hexdigest()
    cfg["periods"][0]["tax_replaces"] = {
        sha256(new.content).hexdigest(): old_fp,
        sha256(other.content).hexdigest(): old_fp,
    }
    with pytest.raises(HttpError):
        upload(user, owner, new, corrects=1)
    first = confirm(user, upload(user, owner, old))
    args = prep(user)
    approvals["salary-1"] = {"digest": args["digest"]}
    services.close_salary_month(user, **args, approval_ref="salary-1")
    locked = services.locked_salary_snapshot(MONTH)
    assert locked["rows"][0]["columns"]["AV"] == "100.00"
    with pytest.raises(HttpError):
        upload(user, owner, new, corrects=1)
    approvals["reopen-1"] = {"digest": args["digest"], "code": "correction-approved"}
    services.reopen_salary_month(
        user,
        month=MONTH,
        version=1,
        expected_revision=services.close_dashboard(user, month=MONTH)["revision"],
        reason="合成补发核准",
        approval_ref="reopen-1",
        idempotency_key=uuid4(),
    )
    amounts["AR"] = "230.00"
    services.save_monthly_adjustment(
        user, employee.pk, **payload(expected_version=2, amounts=amounts, arrears_formula="200+30")
    )
    assert taxable_wages_for_people(START, [employee.pk])[employee.pk] == 7200
    assert services.monthly_salary_trial(user, month=MONTH)["items"][0]["columns"]["AV"] is None
    return user, employee, owner, approvals, locked, first, old, new, other


@pytest.mark.parametrize("prepared_case", [("TAX",)], indirect=True)
@pytest.mark.parametrize(
    "labor_reopened", [("B2", "NON_CONTINUOUS_LABOR"), ("B3", "CONTINUOUS_LABOR")], indirect=True
)
def test_actual_labor_replacement_relocks_without_rewriting_original(
    labor_reopened, identity, settings
):
    user, employee, owner, approvals, locked, first, old, new, other = labor_reopened
    ordinary = upload(user, owner, new)
    assert "deduction_already_confirmed" in ordinary["issues"]
    assert "file_already_confirmed" in upload(user, owner, old, corrects=1)["issues"]
    with pytest.raises(HttpError):
        upload(user, owner, new, corrects=2)
    unlisted = tax_file("B2", rows=[(employee.name, "7200.00", "333.00")])
    assert "source_attribution_unconfirmed" in upload(user, owner, unlisted, corrects=1)["issues"]
    batch = upload(user, owner, new, corrects=1)
    assert batch["issues"] == [] and not batch["can_confirm"]
    revision = services.close_dashboard(user, month=MONTH)["revision"]
    args = dict(
        expected_version=batch["version"],
        corrects_version=1,
        expected_draft_revision=revision,
        idempotency_key=uuid4(),
    )
    with pytest.raises(PermissionDenied):
        services.confirm_statutory_batch(user, batch["id"], **args)
    grant = grant_operation(identity[1], CORRECT)
    assert services.get_statutory_batch(user, batch["id"])["can_confirm"]
    with pytest.raises(HttpError):
        confirm(user, batch, key=uuid4())
    with pytest.raises(HttpError):
        services.confirm_statutory_batch(
            user, batch["id"], **{**args, "expected_draft_revision": revision - 1}
        )
    manifest = settings.PAYROLL_STATUTORY_IMPORT_CONFIG["periods"][0]
    fp = sha256(new.content).hexdigest()
    manifest["source_sha256"].remove(fp)
    with pytest.raises(HttpError):
        services.confirm_statutory_batch(user, batch["id"], **args)
    manifest["source_sha256"].insert(1, fp)
    done = services.confirm_statutory_batch(user, batch["id"], **args)
    assert services.confirm_statutory_batch(user, batch["id"], **args) == done
    assert not upload(user, owner, other, corrects=1)["can_confirm"]
    grant.delete()
    with pytest.raises(PermissionDenied):
        services.confirm_statutory_batch(user, batch["id"], **args)
    grant_operation(identity[1], CORRECT)
    from modules.iam.models import PermissionScope

    PermissionScope.objects.filter(
        person=identity[1], permission__codename="confirm_statutory_imports"
    ).delete()
    with pytest.raises(PermissionDenied):
        services.confirm_statutory_batch(user, batch["id"], **args)
    root = m.PayrollStatutoryPosting.objects.get(person=employee, kind="TAX")
    assert root.personal == 100 and root.batch_id == first["id"]
    assert list(
        root.tax_revisions.order_by("salary_version").values_list(
            "salary_version", "reported_wage", "personal"
        )
    ) == [(1, 7000, 100), (2, 7200, Decimal("115.37"))]
    with pytest.raises(DatabaseError), transaction.atomic():
        root.tax_revisions.update(personal=0)
    v2 = prep(user)
    approvals["salary-2"] = {"digest": v2["digest"]}
    services.close_salary_month(user, **v2, approval_ref="salary-2")
    assert services.locked_salary_snapshot(MONTH, version=1, current_only=False) == locked
    current = services.locked_salary_snapshot(MONTH)
    (row,) = current["rows"]
    assert current["version"] == 2 and row["columns"]["AV"] == "115.37"
    assert row["source_refs"]["tax"] == f"{done['id']}@{done['version']}:{MONTH}"
    assert row["settlement_allocations"]["TAX"][0]["columns"]["AV"] == "115.37"


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("prepared_case", [("TAX",)], indirect=True)
@pytest.mark.parametrize("labor_reopened", [("B2", "NON_CONTINUOUS_LABOR")], indirect=True)
def test_two_new_labor_receipts_compete_for_one_reopened_version(labor_reopened, identity):
    user, employee, owner, _, _, _, _, new, other = labor_reopened
    grant_operation(identity[1], CORRECT)
    batches = [upload(user, owner, f, corrects=1) for f in (new, other)]
    revision = services.close_dashboard(user, month=MONTH)["revision"]
    barrier = Barrier(2, timeout=20)

    def run(batch):
        close_old_connections()
        try:
            actor = type(user).objects.get(pk=user.pk)
            barrier.wait()
            services.confirm_statutory_batch(
                actor,
                batch["id"],
                expected_version=batch["version"],
                corrects_version=1,
                expected_draft_revision=revision,
                idempotency_key=uuid4(),
            )
            return 200
        except HttpError as exc:
            return exc.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(run, batches)) == [200, 409]
    assert (
        m.PayrollWholeTaxRevision.objects.filter(posting__person=employee, salary_version=2).count()
        == 1
    )
    assert (
        m.PayrollStatutoryFile.objects.filter(claimed=True, batch__corrects_version=1).count() == 1
    )


@pytest.mark.parametrize("prepared_case", [("TAX",)], indirect=True)
def test_multi_slip_partial_replacement_preserves_unreplaced_slip_and_supports_chained_corrections(
    prepared_case, identity, settings
):
    user, employee, _, approvals = prepared_case
    profile = m.PayrollProfileVersion.objects.get(profile__person=employee)
    owner = profile.payroll_entity
    grant_operation(identity[1], MANAGE)
    grant_operation(identity[1], CONFIRM)
    grant_operation(identity[1], CORRECT)
    save_person_identity(person_id=employee.pk, id_number=DOC, actor=user)

    def emp_b1(value):
        return tax_file("B1", rows=[(employee.name, DOC, value)])

    slip_a = emp_b1(70)
    slip_b = emp_b1(30)
    slip_a2 = emp_b1(80)
    slip_b2 = emp_b1(35)
    unmapped = emp_b1(82)
    cfg = configure(settings, owner, [slip_a, slip_b, slip_a2, slip_b2, unmapped])
    cfg["periods"][0]["tax_replaces"] = {
        sha256(slip_a2.content).hexdigest(): sha256(slip_a.content).hexdigest(),
        sha256(slip_b2.content).hexdigest(): sha256(slip_b.content).hexdigest(),
    }

    staged = services.stage_statutory_batch(
        user,
        salary_month=MONTH,
        fee_month=MONTH,
        entity_id=owner.pk,
        files=[
            SimpleUploadedFile(slip_a.filename, slip_a.content),
            SimpleUploadedFile(slip_b.filename, slip_b.content),
        ],
        idempotency_key=uuid4(),
    )
    for row in staged["rows"]:
        staged = services.review_statutory_row(
            user,
            staged["id"],
            row_id=row["id"],
            expected_version=staged["version"],
            decision="MERGE_TAX_SLIPS",
            reason="合并同月两张工资薪金原件",
            idempotency_key=uuid4(),
        )
    confirm(user, staged)
    assert services.monthly_salary_trial(user, month=MONTH)["items"][0]["columns"]["AV"] == "100.00"

    # 首锁前显式更正（corrects_version=0）：缺映射或重复旧件拒绝，单张替代保留未动 30 元 -> 110.00
    no_map = upload(user, owner, unmapped, corrects=0)
    assert "correction_replacement_unconfirmed" in no_map["issues"] and not no_map["can_confirm"]
    dup_old = upload(user, owner, slip_b, corrects=0)
    assert "file_already_confirmed" in dup_old["issues"] and not dup_old["can_confirm"]

    rev0 = services.close_dashboard(user, month=MONTH)["revision"]
    corr1 = upload(user, owner, slip_a2, corrects=0)
    assert corr1["can_confirm"]
    services.confirm_statutory_batch(
        user,
        corr1["id"],
        expected_version=corr1["version"],
        corrects_version=0,
        expected_draft_revision=rev0,
        idempotency_key=uuid4(),
    )
    assert services.monthly_salary_trial(user, month=MONTH)["items"][0]["columns"]["AV"] == "110.00"

    # 锁账 V1 后反锁，连续两次更正（先替换 B 30->35 得 115，未重锁前再替换 A2 80->85 得 120）
    v1 = prep(user)
    approvals["multi-lock-1"] = {"digest": v1["digest"]}
    services.close_salary_month(user, **v1, approval_ref="multi-lock-1")
    assert services.locked_salary_snapshot(MONTH)["rows"][0]["columns"]["AV"] == "110.00"

    approvals["multi-reopen-1"] = {"digest": v1["digest"], "code": "correction-approved"}
    services.reopen_salary_month(
        user,
        month=MONTH,
        version=1,
        expected_revision=services.close_dashboard(user, month=MONTH)["revision"],
        reason="分拆税单更正",
        approval_ref="multi-reopen-1",
        idempotency_key=uuid4(),
    )

    slip_a3 = emp_b1(85)
    fp_a3 = sha256(slip_a3.content).hexdigest()
    cfg["periods"][0]["source_sha256"].append(fp_a3)
    cfg["periods"][0]["tax_replaces"][fp_a3] = sha256(slip_a2.content).hexdigest()

    rev1 = services.close_dashboard(user, month=MONTH)["revision"]
    corr2 = upload(user, owner, slip_b2, corrects=1)
    assert corr2["can_confirm"]
    services.confirm_statutory_batch(
        user,
        corr2["id"],
        expected_version=corr2["version"],
        corrects_version=1,
        expected_draft_revision=rev1,
        idempotency_key=uuid4(),
    )
    assert services.monthly_salary_trial(user, month=MONTH)["items"][0]["columns"]["AV"] == "115.00"

    rev2 = services.close_dashboard(user, month=MONTH)["revision"]
    corr3 = upload(user, owner, slip_a3, corrects=1)
    assert corr3["can_confirm"]
    done3 = services.confirm_statutory_batch(
        user,
        corr3["id"],
        expected_version=corr3["version"],
        corrects_version=1,
        expected_draft_revision=rev2,
        idempotency_key=uuid4(),
    )
    assert services.monthly_salary_trial(user, month=MONTH)["items"][0]["columns"]["AV"] == "120.00"

    v2 = prep(user)
    approvals["multi-lock-2"] = {"digest": v2["digest"]}
    services.close_salary_month(user, **v2, approval_ref="multi-lock-2")
    snap2 = services.locked_salary_snapshot(MONTH)
    assert snap2["version"] == 2 and snap2["rows"][0]["columns"]["AV"] == "120.00"
    assert snap2["rows"][0]["source_refs"]["tax"] == f"{done3['id']}@{done3['version']}:{MONTH}"
    root = m.PayrollStatutoryPosting.objects.get(person=employee, kind="TAX")
    assert list(root.tax_revisions.order_by("pk").values_list("salary_version", "personal")) == [
        (1, Decimal("100.00")),
        (1, Decimal("110.00")),
        (2, Decimal("115.00")),
        (2, Decimal("120.00")),
    ]
