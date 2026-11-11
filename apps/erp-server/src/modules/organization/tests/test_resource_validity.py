from datetime import date, datetime

import pytest

from modules.organization.use_cases.resource_validity import ValidityMode, resource_is_selectable

DAY = date(2026, 11, 9)


@pytest.mark.parametrize("offset,expected", [(-1, False), (0, True), (1, True), (2, False)])
def test_date_range_includes_both_boundaries(offset, expected):
    from datetime import timedelta

    assert (
        resource_is_selectable(
            business_enabled=True,
            mode=ValidityMode.DATE_RANGE,
            business_day=DAY + timedelta(days=offset),
            valid_from=DAY,
            valid_until=DAY + timedelta(days=1),
        )
        is expected
    )


@pytest.mark.parametrize("mode", list(ValidityMode))
def test_business_disabled_cannot_be_overridden(mode):
    assert not resource_is_selectable(
        business_enabled=False, mode=mode, business_day=DAY, valid_from=DAY, valid_until=DAY
    )


@pytest.mark.parametrize(
    "mode,expected",
    [(ValidityMode.ALWAYS_ENABLED, True), (ValidityMode.ALWAYS_DISABLED, False)],
)
def test_permanent_modes_without_dates(mode, expected):
    assert resource_is_selectable(business_enabled=True, mode=mode, business_day=DAY) is expected


@pytest.mark.parametrize("start,end", [(None, DAY), (DAY, None), (date(2026, 11, 10), DAY)])
def test_invalid_range_is_rejected(start, end):
    with pytest.raises(ValueError):
        resource_is_selectable(
            business_enabled=True,
            mode=ValidityMode.DATE_RANGE,
            business_day=DAY,
            valid_from=start,
            valid_until=end,
        )


@pytest.mark.parametrize(
    "overrides",
    [
        {"business_day": datetime(2026, 11, 9)},
        {"mode": "UNKNOWN"},
        {"business_enabled": "false"},
        {"valid_from": "2026-11-09"},
    ],
)
def test_unparsed_inputs_are_rejected(overrides):
    options = dict(business_enabled=True, mode=ValidityMode.ALWAYS_ENABLED, business_day=DAY)
    options.update(overrides)
    with pytest.raises(ValueError):
        resource_is_selectable(**options)
