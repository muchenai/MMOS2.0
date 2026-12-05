from datetime import UTC, date, datetime

import pytest

from modules.hr.candidate_intake_policy import CandidateIntakeOutcome
from modules.hr.use_cases.candidate_intake import (
    CandidateSourceRow,
    CandidateSupplementCriteria,
    RecruitmentLinkStatus,
    candidate_batch_date,
    preview_candidate_intake,
    preview_candidate_supplement,
)

DAY = date(2026, 11, 12)
TRAINING = "培训中"


@pytest.mark.parametrize(
    ("number", "sources", "expected"),
    [
        (None, {}, RecruitmentLinkStatus.MISSING),
        ("R1", None, RecruitmentLinkStatus.INCOMPLETE),
        ("R1", {"R1": ["candidate-1"]}, RecruitmentLinkStatus.READY),
        ("R1", {"R1": ["older-record"]}, RecruitmentLinkStatus.DUPLICATE),
    ],
)
def test_preview_checks_recruitment_number_without_changing_intake(number, sources, expected):
    row = CandidateSourceRow("candidate-1", number, DAY, TRAINING, False)
    (result,) = preview_candidate_intake([row], business_date=DAY, recruitment_sources=sources)
    assert result.outcome == CandidateIntakeOutcome.INTERNAL
    assert result.recruitment_link == expected


def test_preview_detects_conflict_with_ineligible_row_in_batch():
    rows = [
        CandidateSourceRow("candidate-1", "R1", DAY, TRAINING, False),
        CandidateSourceRow("candidate-2", "R1", date(2026, 11, 11), TRAINING, False),
    ]
    first, second = preview_candidate_intake(rows, business_date=DAY, recruitment_sources={})
    assert first.recruitment_link == RecruitmentLinkStatus.DUPLICATE
    assert second.outcome == CandidateIntakeOutcome.SKIP
    assert second.recruitment_link == RecruitmentLinkStatus.NOT_APPLICABLE


def test_preview_rejects_duplicate_source_ids():
    row = CandidateSourceRow("candidate-1", "R1", DAY, TRAINING, False)
    with pytest.raises(ValueError, match="distinct source record IDs"):
        preview_candidate_intake([row, row], business_date=DAY, recruitment_sources={})


def test_candidate_batch_date_uses_beijing_midnight():
    assert candidate_batch_date(datetime(2026, 11, 11, 15, 59, tzinfo=UTC)) == date(2026, 11, 11)
    assert candidate_batch_date(datetime(2026, 11, 11, 16, 0, tzinfo=UTC)) == DAY


def test_candidate_batch_date_rejects_ambiguous_local_time():
    with pytest.raises(ValueError, match="time zone"):
        candidate_batch_date(datetime(2026, 11, 11, 16, 0))


@pytest.mark.parametrize(
    ("criteria", "expected"),
    [
        (CandidateSupplementCriteria(name="Lee"), ["internal", "external", "unknown"]),
        (
            CandidateSupplementCriteria(arrival_from=DAY, arrival_through=DAY),
            ["external", "other", "unknown"],
        ),
        (
            CandidateSupplementCriteria(name="Lee", arrival_from=DAY, arrival_through=DAY),
            ["external", "unknown"],
        ),
    ],
)
def test_supplement_selects_source_rows_without_scheduled_status_gate(criteria, expected):
    rows = [
        CandidateSourceRow("internal", "R1", date(2026, 11, 11), None, False, name="【测试】Lee"),
        CandidateSourceRow("external", "R2", DAY, None, True, name="Lee"),
        CandidateSourceRow("other", "R1", DAY, None, False, name="Other"),
        CandidateSourceRow("unknown", "R3", DAY, None, None, name="lee-2"),
    ]
    results = preview_candidate_supplement(rows, criteria=criteria, recruitment_sources={})
    assert [row.source_record_id for row in results] == expected
    for row in results:
        if row.source_record_id == "external":
            assert row.outcome == CandidateIntakeOutcome.EXTERNAL
        elif row.source_record_id == "unknown":
            assert row.outcome == CandidateIntakeOutcome.REVIEW
        else:
            assert row.outcome == CandidateIntakeOutcome.INTERNAL
            assert row.recruitment_link == RecruitmentLinkStatus.DUPLICATE


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"name": "  "},
        {"name": "Lee", "arrival_from": DAY},
        {"arrival_from": DAY, "arrival_through": date(2026, 11, 11)},
    ],
)
def test_supplement_rejects_invalid_criteria(kwargs):
    with pytest.raises(ValueError, match="Candidate supplement"):
        CandidateSupplementCriteria(**kwargs)
