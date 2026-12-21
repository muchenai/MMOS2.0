"""修订 39：真实封口工资、申报版本与合成税单从预检至财务确认、试算、归属勾稽。"""

from decimal import Decimal as D
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from tests.test_monthly_salary_batch2 import payload

from modules.payroll import models as m
from modules.payroll import services
from modules.payroll.tests.test_split_tax import DOC, MONTH, confirm, internal_row, stage
from modules.payroll.tests.test_split_tax import case as case
from modules.payroll.tests.test_statutory_batches import review
from modules.payroll.tests.test_statutory_batches import setup_data as setup_data
from modules.payroll.tests.test_statutory_import import (
    NAME,
    StatutoryFile,
    candidate,
    check,
    tax_file,
)
from modules.payroll.use_cases import statutory_batches as service
from modules.payroll.use_cases.close_attribution import allocations, prepare_entity_context
from modules.payroll.use_cases.filing_read import income_sources
from modules.payroll.use_cases.filing_templates import DIRECTORY, DOCUMENT_TYPES, TEMPLATES
from modules.payroll.use_cases.monthly_adjustments import save_monthly_adjustment
from modules.payroll.use_cases.statutory_batches_read import confirmed_deduction_context

pytestmark = pytest.mark.django_db
RULES = {"B2": ("非连续劳务", "一般劳务报酬所得"), "B3": ("连续劳务", "其他连续劳务报酬")}


def part(entity, tax_type, amount, project=""):
    return dict(entity_id=entity.pk, tax_type=tax_type, amount=str(amount), project=project)


def declare(c, parts, *, compensation=None):
    src = income_sources(MONTH, [c.p.pk])[c.p.pk]
    versions = m.TaxFilingVersion.objects.filter(month=MONTH, person_id=c.p.pk)
    result = services.tax_filings.confirm(
        c.actor,
        month="2026-12",
        person_id=c.p.pk,
        expected_version=versions.count(),
        source_digest=src["source_digest"],
        parts=parts,
        compensation=compensation,
        compensation_entity_id=None,
        compensation_tax_type=None,
        compensation_project="",
        document_type=DOCUMENT_TYPES[0],
        reason="按合成原件复核",
        idempotency_key=uuid4(),
    )
    return versions.get(version=result["version"])


@pytest.fixture
def ready(case, settings):
    c = case
    settings.PAYROLL_STATUTORY_IMPORT_CONFIG = {
        "fee_month_offset": 1,
        "rules": {"chongqing_entity_ids": [c.a.pk], "weiming_entity_id": c.b.pk},
    }
    m.PayrollProfileVersion.objects.filter(pk=c.last.pk).update(tax_type="WAGES_SALARIES")
    m.PayrollProfileVersion.objects.filter(profile__person=c.p).update(p_amount=D("12000"))
    assert income_sources(MONTH, [c.p.pk])[c.p.pk]["au"] == "12000.00"
    return c


def labor_income(c, template):
    kind, project = RULES[template]
    return part(c.b, kind, "4000.00", project)


@pytest.mark.parametrize("template", RULES)
def test_salary_default_cannot_hide_labor_or_match_full_au(ready, template):
    c = ready
    wages = part(c.b, "工资薪金", 8000)
    labor = labor_income(c, template)
    declare(c, [wages, labor])
    good = tax_file(template, rows=[(NAME, "4000.00", "18.52")])
    wrong = tax_file(template, rows=[(NAME, "12000", "100")])
    bad = stage(c, file=wrong)
    assert "filing_part_mismatch" in bad["issues"]
    with pytest.raises(HttpError):
        confirm(c, bad)
    first = stage(c, file=good)
    row = first["rows"][0]
    assert row["income_project"] == RULES[template][1]
    assert row["candidates"][0]["filing_amount"] == "4000.00"
    assert row["candidates"][0]["taxable_wage"] == "12000.00"
    assert first["can_confirm"] and row["person_id"] == c.p.pk
    confirm(c, first)
    assert internal_row(c)["columns"]["AV"] is None
    duplicate = stage(c, file=good)
    assert "file_already_confirmed" in duplicate["issues"]
    new_copy = stage(c, file=tax_file(template, rows=[(NAME, "4000", "10.50")]))
    assert "filing_part_duplicate" in new_copy["issues"]
    second = stage(c, file=tax_file("B1", rows=[(NAME, DOC, "-2.51")]))
    assert second["issues"] == ["multiple_tax_slips"]
    assert second["rows"][0]["related_slips"][0]["tax"] == "18.52"
    batch = review(c.actor, second, second["rows"][0], "VERIFY_TAX_SLIPS")
    confirm(c, batch)
    assert service.confirmed_deductions_for_people(MONTH, [c.p.pk])[c.p.pk]["AV"] == D("16.01")
    trial = internal_row(c)
    assert trial["columns"]["AV"] == "16.01" and trial["columns"]["AU"] == "12000.00"
    trial["columns"]["AZ"] = "0.00"
    splits = allocations(trial, c.p, MONTH, prepare_entity_context(MONTH, [c.p.pk]))
    assert len(splits["BANK"]) == 1
    assert {r["tax_type"]: (r["columns"]["AU"], r["columns"]["AV"]) for r in splits["TAX"]} == {
        "工资薪金": ("8000.00", "-2.51"),
        RULES[template][0]: ("4000.00", "18.52"),
    }
    profiles = m.PayrollProfileVersion.objects.filter(profile__person=c.p)
    profiles.update(p_amount=D("11900"))
    declare(c, [dict(wages, amount="7900"), labor])
    profiles.update(p_amount=D("12000"))
    assert internal_row(c)["columns"]["AV"] is None
    invalid = stage(c, file=tax_file(template, rows=[(NAME, 4000, "3.22")]))
    assert invalid["rows"][0]["filing_difference"] == "-100.00"
    assert "filing_total_mismatch" in invalid["issues"] and not invalid["can_confirm"]


def test_cross_owner_has_one_result_per_verified_part(ready):
    c = ready
    declare(c, [part(c.a, "工资薪金", 8000), labor_income(c, "B2")])
    confirm(c, stage(c, side="a"))
    staged = stage(c, file=tax_file("B2", rows=[(NAME, 4000, "35.31")]))
    assert staged["rows"][0]["related_slips"][0]["entity_id"] == c.a.pk
    batch = review(c.actor, staged, staged["rows"][0], "MERGE_TAX_SLIPS")
    confirm(c, batch)
    result = confirmed_deduction_context(MONTH, [c.p.pk])[c.p.pk]
    assert result["values"]["AV"] == D("22.96")
    assert result["split_tax"]["by_entity"] == {c.a.pk: D("-12.35"), c.b.pk: D("35.31")}


def test_unfiled_or_stale_self_service_labor_never_defaults_to_au(ready):
    c = ready
    m.PayrollProfileVersion.objects.filter(pk=c.last.pk).update(tax_type="NON_CONTINUOUS_LABOR")
    source = tax_file("B2", rows=[(NAME, "12000", "0")])
    assert "filing_unconfirmed" in stage(c, file=source)["issues"]
    parts = [dict(labor_income(c, "B2"), amount="12000")]
    declare(c, parts)
    prior = stage(c, file=source)
    assert prior["can_confirm"]
    declare(c, parts)
    with pytest.raises(HttpError, match="重新上传"):
        confirm(c, prior)
    confirm(c, stage(c, file=source))
    assert internal_row(c)["columns"]["AV"] == "0.00"
    declare(c, parts)
    assert internal_row(c)["columns"]["AV"] is None
    again = stage(c, file=source)
    assert again["issues"] == ["filing_recheck_required"]
    with pytest.raises(HttpError):
        confirm(c, again)
    checked = review(c.actor, again, again["rows"][0], "VERIFY_TAX_SLIPS")
    confirm(c, checked)
    assert internal_row(c)["columns"]["AV"] == "0.00"
    assert "file_already_confirmed" in stage(c, file=source)["issues"]
    assert (
        m.PayrollStatutoryFile.objects.filter(claimed=True, reverified_from__isnull=False).count()
        == 1
    )


def test_select_only_the_verified_name_and_project():
    wages = dict(id="1", entity_id=20, tax_type="工资薪金", project="", amount=D("8000"))
    labor = dict(
        id="2", entity_id=20, tax_type="非连续劳务", project="一般劳务报酬所得", amount=D("4000")
    )
    filing = {"version": 7, "valid": True, "au": D("12000"), "parts": [wages, labor]}
    common = dict(name=NAME, taxable_wage=D("12000"))
    first = candidate(**common, filing=filing)
    second = candidate(
        **common,
        person_id=2,
        employee_no="MCE-222",
        document_number="OTHER002",
        filing={**filing, "valid": False},
    )
    source = tax_file("B2", rows=[(NAME, 4000, "9.87")])
    row = check([source], [first, second]).files[0].rows[0]
    assert row.issue == "ambiguous_person" and row.person_id is None and row.selectable_ids == (1,)
    assert row.filing_hints["1"]["amount"] == "4000.00"
    wrong = tax_file(
        "B2",
        rows=[(NAME, 4000, "9.87")],
        mutate=lambda s: setattr(s["E4"], "value", "法律援助补贴劳务报酬"),
    )
    assert check([wrong], [first]).files[0].rows[0].issue == "filing_project_missing"


@pytest.mark.parametrize("filename", TEMPLATES.values())
def test_filing_template_rejected_as_tax_result(filename):
    source = StatutoryFile(
        entity_id=20, filename=filename, content=(DIRECTORY / filename).read_bytes()
    )
    assert check([source]).files[0].issue == "filing_template_instead_of_result"


def test_replaced_filing_invalidates_waiver_even_if_au_unchanged(ready):
    c = ready
    parts = [part(c.b, "工资薪金", 12000)]
    first = declare(c, parts)
    services.set_tax_waiver(
        c.actor,
        month=MONTH,
        person_id=c.p.pk,
        expected_revision=m.MonthlyPayrollDraft.objects.get(cycle=c.cycle).revision,
        reason="合成审批豁免",
        authority_ref="waiver-1",
        active=True,
        idempotency_key=uuid4(),
    )
    assert m.PayrollTaxWaiver.objects.get().filing_version_id == first.pk
    assert internal_row(c)["columns"]["AV"] == "0.00"
    declare(c, parts)
    assert internal_row(c)["columns"]["AV"] is None


def test_result_operations_are_scoped_independently_from_filing_preparation(ready, settings):
    c = ready
    declare(c, [part(c.b, "工资薪金", 12000)])
    source = tax_file("B1", rows=[(NAME, DOC, "30.50")])
    activate_granular_permissions()
    user, person = create_ready_actor(settings, suffix="stat-batch-scope")
    attach_company_fixture(person)
    for code in ("payroll.view_monthly_salary_trial", service.MANAGE, service.CONFIRM):
        grant_operation(person, code, scope="all")
    scope = m.PayrollEntityScope.objects.create(user=user, purpose="TAX")
    scope.entities.add(c.b)
    batch = stage(c, file=source, user=user)
    assert batch["can_confirm"]
    scope.entities.set([c.a])
    assert not service.list_statutory_batches(user, salary_month=MONTH)["count"]
    with pytest.raises(Http404):
        service.get_statutory_batch(user, batch["id"])
    with pytest.raises(PermissionDenied):
        stage(c, file=source, user=user)
    with pytest.raises(PermissionDenied):
        confirm(c, batch, user=user)


def test_compensation_needs_explicit_finance_review_and_does_not_reduce_au_twice(ready):
    c = ready
    c.amounts.update(AQ="2000", AT="-2000")
    save_monthly_adjustment(
        c.actor,
        c.p.pk,
        **payload(
            expected_version=1,
            approval_ref="approved-synthetic",
            amounts=c.amounts,
            arrears_formula="",
            taxable_arrears_formula="",
        ),
    )
    declare(c, [part(c.b, "工资薪金", 10500)], compensation="1500")
    staged = stage(c, file=tax_file("B1", rows=[(NAME, DOC, "30.50")]))
    assert staged["issues"] == ["multiple_tax_slips"]
    row = staged["rows"][0]
    assert row["filing_parts"][0]["amount"] == "1500.00"
    batch = review(c.actor, staged, row, "MERGE_TAX_SLIPS")
    confirm(c, batch)
    data = internal_row(c)
    assert data["columns"]["AU"] == "12000.00" and data["columns"]["AV"] == "30.50"
    assert data["filing_income_by_part"] == {
        (c.b.pk, "工资薪金"): D("10500"),
        (c.b.pk, "一次性补偿"): D("1500"),
    }
    assert sum(data["actual_tax_by_part"].values()) == D("30.50")


def test_tax_a_ambiguous_class_must_be_selected_from_filed_parts(ready):
    c = ready
    declare(c, [part(c.a, "工资薪金", 8000), part(c.a, "连续劳务", 4000, "其他连续劳务报酬")])
    staged = stage(c, side="a")
    row = next(r for r in staged["rows"] if r["person_id"] == c.p.pk)
    assert row["allowed_decisions"] == ["SELECT_PART"]
    assert {p["id"] for p in row["filing_parts"]} == {"1", "2"}
    args = dict(
        row_id=row["id"],
        expected_version=staged["version"],
        decision="SELECT_PART",
        reason="按税单原件人工核对",
    )
    with pytest.raises(HttpError):
        service.review_statutory_row(
            c.actor, staged["id"], **args, filing_part_id="7", idempotency_key=uuid4()
        )
    reviewed = service.review_statutory_row(
        c.actor, staged["id"], **args, filing_part_id="2", idempotency_key=uuid4()
    )
    confirm(c, reviewed)
    bound = m.PayrollStatutoryRow.objects.get(person=c.p)
    assert bound.filing_part_id == "2" and bound.income_project == "其他连续劳务报酬"


def test_correcting_one_result_preserves_original_and_only_uses_successor(ready):
    c = ready
    declare(c, [part(c.b, "工资薪金", 12000)])
    original = tax_file("B1", rows=[(NAME, DOC, "50.00")])
    confirm(c, stage(c, file=original))
    first = m.PayrollStatutoryRow.objects.get(person=c.p)
    correction = tax_file("B1", rows=[(NAME, DOC, "-1.02")])
    batch = service.stage_statutory_batch(
        c.actor,
        salary_month=MONTH,
        fee_month="2027-01",
        entity_id=c.b.pk,
        files=[SimpleUploadedFile(correction.filename, correction.content)],
        corrects_version=0,
        idempotency_key=uuid4(),
    )
    assert batch["can_confirm"]
    service.confirm_statutory_batch(
        c.actor,
        batch["id"],
        expected_version=batch["version"],
        corrects_version=0,
        expected_draft_revision=m.MonthlyPayrollDraft.objects.get(cycle=c.cycle).revision,
        idempotency_key=uuid4(),
    )
    first.refresh_from_db()
    assert first.reported_tax == D("50") and first.filing_successor.reported_tax == D("-1.02")
    assert internal_row(c)["columns"]["AV"] == "-1.02"
    declare(c, [part(c.b, "工资薪金", 12000)])
    assert "file_already_confirmed" in stage(c, file=original)["issues"]
    assert "filing_recheck_required" in stage(c, file=correction)["issues"]


def test_rechecking_multi_employee_file_keeps_other_ledger_intact(ready):
    c = ready
    parts = [part(c.a, "工资薪金", 12000)]
    declare(c, parts)
    first = confirm(c, stage(c, side="a"))
    assert first["row_count"] == 2
    old = m.PayrollStatutoryPosting.objects.get(person=c.other)
    declare(c, parts)
    again = stage(c, side="a")
    update, retained = again["rows"]
    assert update["issue"] == "filing_recheck_required" and retained["retained"]
    checked = review(c.actor, again, update, "VERIFY_TAX_SLIPS")
    done = confirm(c, checked)
    assert done["rows"][1]["retained"] and done["totals"]["tax"] == "-12.35"
    assert m.PayrollStatutoryPosting.objects.get(person=c.other).pk == old.pk
    assert service.confirmed_deductions_for_people(MONTH, [c.p.pk])[c.p.pk]["AV"] == D("-12.35")


def test_one_file_can_contain_two_different_projects_of_one_labor_type(ready):
    c = ready
    declare(c, [labor_income(c, "B2"), part(c.b, "非连续劳务", 8000, "法律援助补贴劳务报酬")])
    source = tax_file(
        "B2",
        rows=[(NAME, 4000, "7.12"), (NAME, 8000, "-2.07")],
        mutate=lambda s: setattr(s["E5"], "value", "法律援助补贴劳务报酬"),
    )
    batch = stage(c, file=source)
    assert batch["issues"] == ["multiple_tax_slips"]
    for row in batch["rows"]:
        batch = review(c.actor, batch, row, "VERIFY_TAX_SLIPS", key=uuid4())
    confirm(c, batch)
    result = internal_row(c)
    assert result["columns"]["AV"] == "5.05"
    assert result["actual_tax_by_part"] == {(c.b.pk, "非连续劳务"): D("5.05")}
