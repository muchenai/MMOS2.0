from datetime import date

import pytest

from modules.hr.candidate_intake_policy import CandidateIntakeOutcome, candidate_intake_outcome

TODAY = date(2026, 11, 12)
TRAINING = "培训中"


@pytest.mark.parametrize(
    ("arrival", "status", "part_time", "conflict", "expected"),
    [
        (TODAY, TRAINING, False, False, CandidateIntakeOutcome.INTERNAL),
        (TODAY, TRAINING, True, False, CandidateIntakeOutcome.EXTERNAL),
        (TODAY, TRAINING, None, False, CandidateIntakeOutcome.REVIEW),
        (TODAY, TRAINING, False, True, CandidateIntakeOutcome.REVIEW),
        (None, TRAINING, False, False, CandidateIntakeOutcome.REVIEW),
        (date(2026, 11, 11), TRAINING, False, False, CandidateIntakeOutcome.SKIP),
        (TODAY, TRAINING + "-other", False, False, CandidateIntakeOutcome.SKIP),
    ],
)
def test_candidate_intake_outcome(arrival, status, part_time, conflict, expected):
    assert (
        candidate_intake_outcome(
            business_date=TODAY,
            arrival_date=arrival,
            first_day_status=status,
            is_part_time=part_time,
            project_conflict=conflict,
        )
        == expected
    )
