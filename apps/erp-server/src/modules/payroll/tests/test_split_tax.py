"""合成 Excel + 真实工资试算、PG 事务/锁；不连接财务或税务生产服务。"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from hashlib import sha256
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, IntegrityError, close_old_connections, connections, transaction
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from tests.test_monthly_salary_batch2 import _source_fixture, payload

from modules.hr.models import EmploymentAssignment, Person
from modules.organization.models import CompanyCalendarDay, Organization
from modules.payroll import models as m
from modules.payroll.tests.test_statutory_batches import person
from modules.payroll.tests.test_statutory_batches import setup_data as setup_data
from modules.payroll.tests.test_statutory_import import NAME, binary, tax_file
from modules.payroll.use_cases import statutory_batches as service
from modules.payroll.use_cases.close_attribution import allocations, prepare_entity_context
from modules.payroll.use_cases.monthly_adjustments import save_monthly_adjustment
from modules.payroll.use_cases.monthly_salary_trial import _build_trial_rows, monthly_salary_trial
from modules.payroll.use_cases.rate_evidence import month_versions, trial_people
from modules.payroll.use_cases.split_tax import confirmed_tax_parts
from modules.payroll.use_cases.statutory_batches_read import confirmed_deduction_context

pytestmark = pytest.mark.django_db
MONTH = date(2026, 12, 1)
FEE = date(2027, 1, 1)
DOC = "TST0PASS001"


@pytest.fixture
def case(setup_data, settings):
    actor, cycle, a = setup_data
    b = m.PayrollEntity.objects.create(code="tax-split-b", name="合成第二报税主体")
    p = person(setup_data, ident=DOC, name=NAME)
    # A 的真实 BIFF8 合成样板含两行，第二人并未换主体，仍走原正常台账。
    other = person(setup_data, ident="00000123", name="合成员乙")
    Person.objects.filter(pk=p.pk).update(employment_type="FULL_TIME")
    p.refresh_from_db()
    first = m.PayrollProfileVersion.objects.get(profile__person=p)
    first.effective_to, first.p_amount, first.p_unit = date(2026, 12, 10), D("2100.01"), "MONTHLY"
    first.save(update_fields=["effective_to", "p_amount", "p_unit"])
    last = m.PayrollProfileVersion.objects.create(
        profile=first.profile,
        payroll_entity=b,
        version_no=2,
        effective_from=date(2026, 12, 11),
        change_type="TRANSFER",
        tax_type="NON_CONTINUOUS_LABOR",
        salary_line="PROJECT",
        p_amount=D("2100.01"),
        p_unit="MONTHLY",
    )
    cycle.fusion_rows.filter(person=p).update(
        required_work_days=21,
        total_attendance_days=21,
        feishu_details_json={"leaves": [], "annual_leave_observed": True},
    )
    company, _ = Organization.objects.get_or_create(
        organization_type="COMPANY",
        defaults={"organization_code": "tax-tests", "organization_name": "合成公司"},
    )
    EmploymentAssignment.objects.create(
        person=p,
        organization=company,
        company=company,
        employment_type="FULL_TIME",
        effective_from=MONTH,
    )
    CompanyCalendarDay.objects.bulk_create(
        [
            CompanyCalendarDay(
                company=company, day=date(2026, 12, d), is_working_day=d <= 21, updated_by=actor
            )
            for d in range(1, 32)
        ]
    )
    _source_fixture(settings, p.pk)
    amounts = {"AM": None, "AQ": "0", "AR": "0", "AS": "0", "AT": "0"}
    save_monthly_adjustment(
        actor, p.pk, **payload(amounts=amounts, arrears_formula="", taxable_arrears_formula="")
    )
    xls = binary("tax_a.xls")
    # 只在内存里等长替换夹具字符串：权威身份的写入口不接受旧解析器示例中的连字符。
    body = xls.content
    for encoding in ("ascii", "utf-16-le"):
        body = body.replace("TST-PASS-01".encode(encoding), DOC.encode(encoding))
    assert body != xls.content
    xls = replace(xls, content=body)
    xlsx = tax_file("B2", rows=[(p.name, "1100.01", "19.73")])
    policy = {
        "basis": "PAYROLL_PROFILE",
        "switch": "EFFECTIVE_DATE_SPLIT",
        "allocation": "CONFIRMED_WORKDAY_WEIGHTS",
    }
    settings.PAYROLL_CLOSE_CONFIG = {
        "periods": {
            "2026-12": {
                "source_ref": "synthetic-approved-weights",
                "cost_basis": "TAXABLE_PLUS_EMPLOYER",
                "bank": {"basis": "PAYROLL_PROFILE", "switch": "MONTH_END"},
                "tax": policy,
            }
        }
    }
    periods = [
        {
            "kind": "TAX",
            "salary_month": "2026-12",
            "fee_month": "2027-01",
            "entity_id": owner.pk,
            "payroll_entity_ids": [owner.pk],
            "source_ref": f"verified-synthetic-{i}",
            "source_sha256": [sha256(source.content).hexdigest()],
        }
        for i, (owner, source) in enumerate([(a, xls), (b, xlsx)])
    ]
    settings.PAYROLL_STATUTORY_IMPORT_CONFIG = {
        "version": "tax-split-fixture",
        "rules": {"chongqing_entity_ids": [a.pk], "weiming_entity_id": b.pk},
        "periods": periods,
    }
    return SimpleNamespace(
        actor=actor,
        p=p,
        other=other,
        first=first,
        last=last,
        a=a,
        b=b,
        xls=xls,
        xlsx=xlsx,
        periods=periods,
        policy=policy,
        cycle=cycle,
        amounts=amounts,
    )


def stage(c, *, side="b", file=None, user=None, fee=FEE):
    f = file or (c.xls if side == "a" else c.xlsx)
    return service.stage_statutory_batch(
        user or c.actor,
        salary_month=MONTH,
        fee_month=fee,
        entity_id=getattr(c, side).pk,
        files=[SimpleUploadedFile(f.filename, f.content)],
        idempotency_key=uuid4(),
    )


def confirm(c, batch, *, user=None, key=None):
    return service.confirm_statutory_batch(
        user or c.actor,
        batch["id"],
        expected_version=batch["version"],
        idempotency_key=key or uuid4(),
    )


def internal_row(c):
    end = MONTH.replace(day=31)
    return _build_trial_rows(
        c.cycle, month_versions(MONTH, end), [trial_people().get(pk=c.p.pk)], MONTH, end
    )[0]


def publish_file(c, template, rows):
    f = tax_file(template, rows=rows)
    c.periods[1]["source_sha256"].append(sha256(f.content).hexdigest())
    return f


@pytest.mark.parametrize("fee", [MONTH, FEE])
def test_two_confirmed_owners_keep_real_tax_and_wait_for_the_last_cent(case, fee):
    c = case
    for period in c.periods:
        period["fee_month"] = fee.strftime("%Y-%m")
    a, b = stage(c, side="a", fee=fee), stage(c, fee=fee)
    assert a["can_confirm"] and b["can_confirm"], (a["issues"], b["issues"])
    assert b["rows"][0]["candidates"][0]["taxable_wage"] == "1100.01"
    assert confirmed_tax_parts(MONTH, [c.p.pk]) == {}
    confirm(c, a)
    p = confirmed_tax_parts(MONTH, [c.p.pk])[c.p.pk]
    assert p["issue"] and p["av"] is None and not p["by_entity"]
    assert service.confirmed_deductions_for_people(MONTH, [c.p.pk]) == {}
    assert service.confirmed_deductions_for_people(MONTH, [c.other.pk]) == {
        c.other.pk: {"AV": D("0.00")}
    }
    key = uuid4()
    assert confirm(c, b, key=key) == confirm(c, b, key=key)
    proof = confirmed_deduction_context(MONTH, [c.p.pk])[c.p.pk]
    by = {c.a.pk: D("-12.35"), c.b.pk: D("19.73")}
    assert proof["values"] == {"AV": D("7.38")} and proof["labor_wages"] == set()
    assert proof["split_tax"]["by_entity"] == by and proof["split_tax"]["expected_au"] == D(
        "2100.01"
    )
    assert confirmed_tax_parts(FEE, [c.p.pk]) == {}
    assert dict(
        m.PayrollTaxSegmentPosting.objects.filter(person=c.p).values_list(
            "entity_id", "segment_wage"
        )
    ) == {c.a.pk: D("1000.00"), c.b.pk: D("1100.01")}
    assert not m.PayrollStatutoryPosting.objects.filter(person=c.p, kind="TAX").exists()
    row = monthly_salary_trial(c.actor, month=MONTH, employee_no=c.p.employee_no)["items"][0]
    assert row["columns"]["AU"] == "2100.01" and row["columns"]["AV"] == "7.38"
    row = internal_row(c)
    # 单独验证报税底表的分配器；本测试未导入公积金，假设 AZ=0 只用于这次分配器调用。
    row["columns"]["AZ"] = "0.00"
    actual = allocations(row, c.p, MONTH, prepare_entity_context(MONTH, [c.p.pk]))["TAX"]
    assert {r["entity_id"]: D(r["columns"]["AV"]) for r in actual} == by
    with pytest.raises(DatabaseError), transaction.atomic():
        m.PayrollTaxSegmentPosting.objects.filter(person=c.p).update(personal=0)
    with pytest.raises(DatabaseError), transaction.atomic():
        m.PayrollTaxSegmentPosting.objects.filter(person=c.p).delete()
    logs = m.PayrollSensitiveAuditLog.objects.filter(action="STATUTORY_CONFIRM").values_list(
        "detail_json", flat=True
    )
    assert len(logs) == 2 and all(
        log["tax_segment_count"] == 1 and DOC not in str(log) and "19.73" not in str(log)
        for log in logs
    )


@pytest.mark.parametrize(
    "template,kind",
    [("B1", "WAGES_SALARIES"), ("B2", "NON_CONTINUOUS_LABOR"), ("B3", "CONTINUOUS_LABOR")],
)
def test_only_document_and_name_or_exact_subject_remuneration_can_pass(case, template, kind):
    c = case
    m.PayrollProfileVersion.objects.filter(pk=c.last.pk).update(tax_type=kind)
    value = DOC if template == "B1" else "1100.01"
    good = publish_file(c, template, [(NAME, value, "3.02")])
    wrong = publish_file(
        c,
        template,
        [("错误姓名", value, "3.02")] if template == "B1" else [(NAME, "2100.01", "3.02")],
    )
    bad = stage(c, file=wrong)
    assert bad["issues"] == (["name_mismatch"] if template == "B1" else ["taxable_wage_mismatch"])
    with pytest.raises(HttpError, match="导入前请先处理以下问题"):
        confirm(c, bad)
    assert stage(c, file=good)["can_confirm"]


@pytest.mark.parametrize(
    "change", ["policy", "allocation", "gap", "calendar", "absent", "other_fee", "no_mapping"]
)
def test_missing_authority_does_not_fall_back_to_whole_person_or_last_version(
    case, settings, change
):
    c = case
    if change == "policy":
        settings.PAYROLL_CLOSE_CONFIG = {}
    elif change == "allocation":
        del c.policy["allocation"]
    elif change == "gap":
        m.PayrollProfileVersion.objects.filter(pk=c.last.pk).update(
            effective_from=date(2026, 12, 12)
        )
    elif change == "calendar":
        CompanyCalendarDay.objects.filter(day=MONTH).delete()
    elif change == "absent":
        c.cycle.fusion_rows.filter(person=c.p).update(total_attendance_days=19)
    elif change == "other_fee":
        c.periods[0]["fee_month"] = "2026-12"
    else:
        c.policy.update(basis="TAX", version_entities={str(c.last.pk): c.b.pk})
    batch = stage(c)
    assert not batch["can_confirm"] and batch["rows"][0]["person_id"] is None
    with pytest.raises(HttpError):
        confirm(c, batch)
    assert not m.PayrollTaxSegmentPosting.objects.exists()


def test_independent_tax_entity_binding_for_same_payroll_entity(case):
    c = case
    m.PayrollProfileVersion.objects.filter(pk=c.last.pk).update(payroll_entity=c.a)
    other = m.PayrollProfileVersion.objects.get(profile__person=c.other)
    c.policy.update(
        basis="TAX",
        version_entities={str(c.first.pk): c.a.pk, str(c.last.pk): c.b.pk, str(other.pk): c.a.pk},
    )
    c.periods[1]["payroll_entity_ids"] = [c.a.pk]
    assert confirm(c, stage(c, side="a"))["status"] == "CONFIRMED"
    assert confirm(c, stage(c))["status"] == "CONFIRMED"
    assert confirmed_tax_parts(MONTH, [c.p.pk])[c.p.pk]["av"] == D("7.38")


@pytest.mark.parametrize("change", ["au", "weights", "withdraw", "source"])
def test_stale_confirmed_parts_are_immutable_but_not_current(case, settings, change):
    c = case
    confirm(c, stage(c, side="a"))
    confirm(c, stage(c))
    if change == "au":
        save_monthly_adjustment(
            c.actor,
            c.p.pk,
            **payload(
                expected_version=1,
                amounts={**c.amounts, "AM": "0.01"},
                arrears_formula="",
                taxable_arrears_formula="",
            ),
        )
    elif change == "weights":
        m.PayrollProfileVersion.objects.filter(pk=c.first.pk).update(effective_to=date(2026, 12, 9))
        m.PayrollProfileVersion.objects.filter(pk=c.last.pk).update(
            effective_from=date(2026, 12, 10)
        )
    elif change == "source":
        c.periods[1]["source_sha256"] = []
    else:
        settings.PAYROLL_CLOSE_CONFIG = {}
    row = confirmed_tax_parts(MONTH, [c.p.pk])[c.p.pk]
    assert row["issue"] and row["av"] is None and row["by_entity"] == {}
    assert (
        monthly_salary_trial(c.actor, month=MONTH, employee_no=c.p.employee_no)["items"][0][
            "columns"
        ]["AV"]
        is None
    )
    assert m.PayrollTaxSegmentPosting.objects.filter(person=c.p).count() == 2


def test_same_source_same_person_cannot_be_reviewed_as_two_slips(case):
    c = case
    duplicate = publish_file(c, "B2", [(NAME, "1100.01", "3.00")] * 2)
    batch = stage(c, file=duplicate)
    assert batch["issues"] == ["duplicate_tax_source"]
    assert not any(r["allowed_decisions"] for r in batch["rows"])
    with pytest.raises(HttpError):
        confirm(c, batch)


def test_granular_approver_revoked_between_subjects_cannot_confirm_or_replay(case, settings):
    c = case
    activate_granular_permissions()
    approver, identity = create_ready_actor(settings, suffix="tax-parts")
    attach_company_fixture(identity)
    grant_operation(identity, "payroll.view_monthly_salary_trial")
    grant = grant_operation(identity, service.CONFIRM)
    a, b = stage(c, side="a"), stage(c)
    key = uuid4()
    confirm(c, a, user=approver, key=key)
    grant.delete()
    for batch, replay in [(a, key), (b, uuid4())]:
        with pytest.raises(PermissionDenied):
            confirm(c, batch, user=approver, key=replay)
    assert (
        m.PayrollTaxSegmentPosting.objects.count() == 1
        and confirmed_tax_parts(MONTH, [c.p.pk])[c.p.pk]["av"] is None
    )


def raw_whole(c):
    batch = m.PayrollStatutoryBatch.objects.create(
        salary_month=MONTH,
        fee_month=FEE,
        entity=c.a,
        staged_by=c.actor,
        config_digest="a" * 64,
        roster_digest="b" * 64,
    )
    return m.PayrollStatutoryPosting.objects.create(
        batch=batch, person=c.p, kind="TAX", salary_month=MONTH, fee_month=FEE, personal=D("0.00")
    )


def test_database_denies_whole_after_segment_even_outside_import_service(case):
    c = case
    confirm(c, stage(c))
    with pytest.raises(IntegrityError) as err, transaction.atomic():
        raw_whole(c)
    assert err.value.__cause__.diag.constraint_name == "tax_segment_scope_conflict"


def test_prior_whole_is_never_reinterpreted_as_split_actual(case):
    c = case
    b = stage(c)
    posting = raw_whole(c)
    m.PayrollStatutoryBatch.objects.filter(pk=posting.batch_id).update(
        status="CONFIRMED", confirmed_by=c.actor, confirmed_at=timezone.now()
    )
    with pytest.raises(HttpError, match="deduction_already_confirmed"):
        confirm(c, b)
    assert service.confirmed_deductions_for_people(MONTH, [c.p.pk]) == {}
    assert not m.PayrollTaxSegmentPosting.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_confirmations_allow_two_owners_not_two_claims(case):
    c = case
    different = publish_file(c, "B2", [(NAME, "1100.01", "19.73"), None, None])
    # 来源的明细内容相同，强制不同文件指纹，避免 ZIP 写入时刻偶然相同。
    if different.content == c.xlsx.content:
        c.periods[1]["source_sha256"].pop()
        different = publish_file(c, "B2", [(NAME, "1100.01", "19.730")])
    batches = [stage(c, side="a"), stage(c), stage(c, file=different)]
    assert all(b["can_confirm"] for b in batches)
    barrier = Barrier(3, timeout=20)

    def run(batch):
        close_old_connections()
        try:
            barrier.wait()
            return confirm(c, batch)["status"]
        except HttpError as error:
            return error.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(run, batches))
    assert results.count("CONFIRMED") == 2 and results.count(409) == 1
    assert m.PayrollTaxSegmentPosting.objects.filter(person=c.p).count() == 2
    assert confirmed_tax_parts(MONTH, [c.p.pk])[c.p.pk]["av"] == D("7.38")
