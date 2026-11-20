from datetime import date
from decimal import Decimal

import pytest

from modules.annotation import models
from modules.annotation.use_cases.output_queries import fact_result, summarize_output_rows

pytestmark = pytest.mark.django_db


def test_blank_effective_is_output_and_raw_value_is_preserved(sync_fixture):
    f = sync_fixture
    job = f.sync([f.row(产出量="1500", 有效产出量="")])
    assert job.status == "SUCCEEDED"
    fact = models.ProjectOutputFact.objects.get()
    assert fact.effective_quantity == Decimal("1500")
    assert fact.normalized_fields["有效产出量"] is None
    assert fact.raw_fields["有效产出量"] == ""


def test_unaccepted_source_effective_does_not_override_business_output(sync_fixture):
    f = sync_fixture
    job = f.sync([f.row(产出量="200", 有效产出量="60", 确认状态="已确认")])
    assert job.status == "SUCCEEDED"
    fact = models.ProjectOutputFact.objects.get()
    assert fact.effective_quantity == Decimal("200")
    assert fact.normalized_fields["有效产出量"] == "60"
    result = fact_result(fact, {})
    assert Decimal(result["effective_quantity"]) == Decimal("200")
    assert Decimal(result["source_effective_quantity"]) == Decimal("60")


def accepted(f, *, start=date(2026, 10, 1), end=date(2026, 10, 10), status="ACCEPTED"):
    return models.AcceptanceBatch.objects.create(
        project=f.project,
        sequence=1,
        title="Period",
        delivery_scope="Work",
        amount="100",
        period_start=start,
        period_end=end,
        status=status,
        recorded_by=f.actor,
    )


def test_acceptance_changes_read_values_without_changing_original_evidence(sync_fixture):
    f = sync_fixture
    f.sync([f.row(产出量="200", 有效产出量="60")])
    fact = models.ProjectOutputFact.objects.get()
    accepted(f)
    detail = fact_result(fact, {})
    assert Decimal(detail["effective_quantity"]) == Decimal("60")
    assert fact.normalized_fields["有效产出量"] == "60"
    assert Decimal(
        summarize_output_rows(f.project.pk, [fact])["totals"]["effective_quantity"]
    ) == Decimal("60")


@pytest.mark.parametrize("source,expected", [("0", "0"), ("60", "60"), ("", "200")])
def test_accepted_period_preserves_explicit_zero_and_blank_fallback(sync_fixture, source, expected):
    f = sync_fixture
    accepted(f)
    result = f.sync([f.row(产出量="200", 有效产出量=source)])
    assert result.status == "SUCCEEDED"
    fact = models.ProjectOutputFact.objects.get()
    assert fact.effective_quantity == Decimal(expected)
    assert Decimal(fact_result(fact, {})["effective_quantity"]) == Decimal(expected)


@pytest.mark.parametrize("state", ["DRAFT", "SUBMITTED", "INTERNAL_APPROVED", "VOIDED"])
def test_nonaccepted_status_never_uses_source_effective(sync_fixture, state):
    f = sync_fixture
    accepted(f, status=state)
    f.sync([f.row(产出量="200", 有效产出量="60")])
    assert models.ProjectOutputFact.objects.get().effective_quantity == Decimal("200")


def test_partial_acceptance_does_not_cover_other_dates_or_undated_scope(sync_fixture):
    f = sync_fixture
    batch = accepted(f, end=date(2026, 10, 9))
    f.sync([f.row(产出量="200", 有效产出量="60")])
    fact = models.ProjectOutputFact.objects.get()
    assert fact.effective_quantity == Decimal("200")
    batch.period_start = batch.period_end = None
    batch.save()
    assert Decimal(fact_result(fact, {})["effective_quantity"]) == Decimal("200")


def test_repeated_sync_and_acceptance_reversal_keep_raw_values(sync_fixture):
    f = sync_fixture
    rows = [f.row(产出量="200", 有效产出量="60")]
    f.sync(rows)
    fact = models.ProjectOutputFact.objects.get()
    assert f.sync(rows).updated_count == 0
    assert fact.revisions.count() == 1
    batch = accepted(f)
    assert f.sync(rows).updated_count == 1
    fact.refresh_from_db()
    assert fact.effective_quantity == Decimal("60")
    batch.status = "VOIDED"
    batch.save()
    assert Decimal(fact_result(fact, {})["effective_quantity"]) == Decimal("200")
    assert fact.raw_fields["有效产出量"] == "60"
    assert fact.normalized_fields["有效产出量"] == "60"


def test_invalid_effective_still_rejects_row(sync_fixture):
    f = sync_fixture
    job = f.sync([f.row(产出量="200", 有效产出量="not-a-number")])
    assert job.status == "FAILED"
    assert not models.ProjectOutputFact.objects.exists()


def test_final_acceptance_covers_only_output_through_confirmed_date(sync_fixture):
    f = sync_fixture
    batch = accepted(f, start=None, end=None)
    batch.is_final = True
    batch.confirmed_on = date(2026, 10, 10)
    batch.save()
    f.sync([f.row(产出量="200", 有效产出量="60")])
    fact = models.ProjectOutputFact.objects.get()
    assert Decimal(fact_result(fact, {})["effective_quantity"]) == Decimal("60")
    batch.confirmed_on = date(2026, 10, 9)
    batch.save()
    assert Decimal(fact_result(fact, {})["effective_quantity"]) == Decimal("200")
    batch.confirmed_on = None
    batch.save()
    assert Decimal(fact_result(fact, {})["effective_quantity"]) == Decimal("200")


@pytest.mark.parametrize("source, expected", [("60", Decimal("60")), ("0", Decimal(0)), ("", None)])
def test_operating_reads_source_quantity_even_when_project_metrics_use_acceptance(
    sync_fixture, source, expected
):
    from modules.annotation.use_cases.operations.sources import _fact_number
    from modules.annotation.use_cases.output_effective_quantity import apply_effective_quantities
    from modules.annotation.use_cases.project_metric_numbers import number

    f = sync_fixture
    f.sync([f.row(产出量="200", 有效产出量=source)])
    fact = models.ProjectOutputFact.objects.get()
    apply_effective_quantities([fact])
    assert _fact_number(fact, "effective_quantity") == expected
    assert number(fact, "effective_quantity") == (Decimal("200"), "")
