from datetime import date
from decimal import Decimal

import pytest
from ninja.errors import HttpError

from modules.annotation.use_cases.operations import source_maintenance as commands


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-1", "1.1234567"])
def test_source_amount_rejects_nonfinite_negative_or_excess_scale(value):
    with pytest.raises(HttpError):
        commands.source_amount(value)


def test_source_amount_retains_zero_and_six_decimal_precision():
    assert commands.source_amount("0") == Decimal(0)
    assert commands.source_amount("0.123456") == Decimal("0.123456")


def test_month_days_requires_first_day_and_positive_days():
    with pytest.raises(HttpError):
        commands.validate_month_days(date(2026, 10, 2), Decimal(20))
    with pytest.raises(HttpError):
        commands.validate_month_days(date(2026, 10, 1), Decimal(0))
