"""同主体的工资薪金和劳务不能共用一个税额槽。仍复用原预检与授权确认服务。"""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
from hashlib import sha256
from threading import Barrier
from uuid import uuid4

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, close_old_connections, connections, transaction
from ninja.errors import HttpError

from modules.payroll import models as m
from modules.payroll.tests.test_split_tax import (
    DOC,
    FEE,
    MONTH,
    confirm,
    internal_row,
    publish_file,
    stage,
)
from modules.payroll.tests.test_split_tax import case as case
from modules.payroll.tests.test_statutory_batches import setup_data as setup_data
from modules.payroll.use_cases import statutory_batches as service
from modules.payroll.use_cases.close_attribution import allocations, prepare_entity_context
from modules.payroll.use_cases.monthly_salary_trial import monthly_salary_trial
from modules.payroll.use_cases.split_tax import (
    confirmed_segment_people,
    confirmed_tax_parts,
    new_segment,
)
from modules.payroll.use_cases.statutory_batches_read import confirmed_deduction_context
from modules.payroll.use_cases.statutory_batches_roster import collect_evidence

pytestmark = pytest.mark.django_db


def same_owner_b(c):
    m.PayrollProfileVersion.objects.filter(pk=c.first.pk).update(payroll_entity=c.b)
    return publish_file(c, "B1", [(c.p.name, DOC, "-4.02")])


def test_two_income_classes_one_owner_confirm_in_any_order_and_export_actual(case):
    c = case
    b1 = same_owner_b(c)
    first, second = stage(c, file=b1), stage(c)
    assert first["can_confirm"] and second["can_confirm"], (first["issues"], second["issues"])
    assert first["rows"][0]["candidates"][0]["taxable_wage"] == "1000.00"
    assert second["rows"][0]["candidates"][0]["taxable_wage"] == "1100.01"
    confirm(c, second)
    assert confirmed_segment_people(MONTH) == {c.p.pk}
    ctx = confirmed_tax_parts(MONTH, [c.p.pk])[c.p.pk]
    assert ctx["issue"] and not ctx["by_part"] and ctx["av"] is None
    confirm(c, first)
    ctx = confirmed_tax_parts(MONTH, [c.p.pk])[c.p.pk]
    expected = {(c.b.pk, "工资薪金"): D("-4.02"), (c.b.pk, "非连续劳务"): D("19.73")}
    assert ctx["by_part"] == expected and ctx["av"] == D("15.71")
    assert ctx["by_entity"] == {c.b.pk: D("15.71")} and ctx["expected_au"] == D("2100.01")
    assert (
        confirmed_deduction_context(MONTH, [c.p.pk])[c.p.pk]["refs"]["tax_fee_month"] == "2027-01"
    )
    assert not confirmed_segment_people(FEE)
    assert (
        m.PayrollTaxSegmentPosting.objects.filter(person=c.p, expected_parts__isnull=False).count()
        == 2
    )
    row = monthly_salary_trial(c.actor, month=MONTH, employee_no=c.p.employee_no)["items"][0]
    assert row["columns"]["AV"] == "15.71"
    row = internal_row(c)
    row["columns"]["AZ"] = "0.00"  # 分配器测试的合成公积金输入，本案未过账公积金。
    detail = allocations(row, c.p, MONTH, prepare_entity_context(MONTH, [c.p.pk]))["TAX"]
    assert {(r["entity_id"], r["tax_type"]): D(r["columns"]["AV"]) for r in detail} == expected


def test_mixed_templates_require_separate_precheck_not_cross_type_merge(case):
    c = case
    files = [same_owner_b(c), c.xlsx]
    b = service.stage_statutory_batch(
        c.actor,
        salary_month=MONTH,
        fee_month=FEE,
        entity_id=c.b.pk,
        files=[SimpleUploadedFile(f.filename, f.content) for f in files],
        idempotency_key=uuid4(),
    )
    assert not b["can_confirm"] and not any(r["allowed_decisions"] for r in b["rows"])
    with pytest.raises(HttpError):
        confirm(c, b)
    assert not m.PayrollTaxSegmentPosting.objects.exists()


def test_a_mixed_classes_require_an_explicit_tax_type_for_the_source(case):
    c = case
    m.PayrollProfileVersion.objects.filter(pk=c.last.pk).update(payroll_entity=c.a)
    b = stage(c, side="a")
    assert not b["can_confirm"]
    c.periods[0]["tax_types"] = {sha256(c.xls.content).hexdigest(): "WAGES_SALARIES"}
    assert confirm(c, stage(c, side="a"))["status"] == "CONFIRMED"
    assert m.PayrollTaxSegmentPosting.objects.get(person=c.p).tax_type == "工资薪金"
    # 即使已核过B表，后来把该A原件移到另一税类也不能完成原组合。
    c.periods[0]["tax_types"][sha256(c.xls.content).hexdigest()] = "NON_CONTINUOUS_LABOR"
    assert "已变化" in confirmed_tax_parts(MONTH, [c.p.pk])[c.p.pk]["issue"]


def test_revoked_source_in_first_part_prevents_claim_on_second(case):
    c = case
    same_owner_b(c)
    confirm(c, stage(c))
    b1 = publish_file(c, "B1", [(c.p.name, DOC, "-3.00")])
    c.periods[1]["source_sha256"].remove(sha256(c.xlsx.content).hexdigest())
    blocked = stage(c, file=b1)
    assert "deduction_already_confirmed" in blocked["issues"]
    with pytest.raises(HttpError):
        confirm(c, blocked)


@pytest.mark.django_db(transaction=True)
def test_db_lock_prevents_racing_whole_and_class_claim_even_across_salary_months(case):
    c = case
    same_owner_b(c)
    batch = m.PayrollStatutoryBatch.objects.get(pk=stage(c)["id"])
    ev = collect_evidence(
        c.cycle,
        c.b.pk,
        FEE,
        lock=False,
        tax_sources=batch.files.values_list("fingerprint", "template"),
    )
    part = new_segment(batch, c.p.pk, ev.tax_plans[c.p.pk], "非连续劳务", D("19.73"))
    # 故意不走工资月锁：另月的整月税单与本单占用同一费款月，必须由 PostgreSQL 自己裁决。
    whole = m.PayrollStatutoryBatch.objects.create(
        salary_month=FEE,
        fee_month=FEE,
        entity=c.b,
        staged_by=c.actor,
        config_digest="a" * 64,
        roster_digest="b" * 64,
    )
    barrier = Barrier(2, timeout=20)

    def run(is_part):
        close_old_connections()
        try:
            with transaction.atomic():
                barrier.wait()
                if is_part:
                    batch.files.update(claimed=True)
                    part.save(force_insert=True)
                else:
                    m.PayrollStatutoryPosting.objects.create(
                        batch=whole,
                        person=c.p,
                        salary_month=FEE,
                        fee_month=FEE,
                        kind="TAX",
                        personal=D("3.00"),
                    )
            return "inserted"
        except IntegrityError as exc:
            return exc.__cause__.diag.constraint_name
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, [True, False]))
    assert set(results) == {"inserted", "tax_segment_scope_conflict"}
    assert (
        m.PayrollStatutoryPosting.objects.filter(person=c.p).count()
        + m.PayrollTaxSegmentPosting.objects.filter(person=c.p).count()
        == 1
    )
