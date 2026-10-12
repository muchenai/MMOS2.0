from datetime import UTC, date, datetime, timedelta

import pytest
from ninja.errors import HttpError

from modules.hr.lifecycle_policy import resignation_effective_at


def test_last_working_day_finishes_at_next_shanghai_midnight():
    boundary = resignation_effective_at(date(2026, 10, 12))
    assert boundary.isoformat() == "2026-10-13T00:00:00+08:00"
    assert boundary.astimezone(UTC).isoformat() == "2026-10-12T16:00:00+00:00"
    assert (boundary - timedelta(microseconds=1)).date() == date(2026, 10, 12)


@pytest.mark.parametrize(
    "last,expected",
    [
        (date(2026, 12, 31), date(2027, 1, 1)),
        (date(2028, 2, 28), date(2028, 2, 29)),
        (date(2028, 2, 29), date(2028, 3, 1)),
    ],
)
def test_year_and_leap_day_boundaries(last, expected):
    assert resignation_effective_at(last).date() == expected


@pytest.mark.parametrize("value", ["2026-10-12", None, True, datetime(2026, 10, 12), date.max])
def test_untyped_or_overflow_input_not_interpreted(value):
    with pytest.raises(HttpError) as error:
        resignation_effective_at(value)
    assert error.value.status_code == 422
