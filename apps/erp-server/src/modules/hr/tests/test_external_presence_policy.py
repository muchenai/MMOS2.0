"""仅验证MMOS-12已确认时间语义，不访问数据库或飞书。"""

from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from modules.hr.external_presence_policy import InactivityAction, evaluate_external_inactivity


@pytest.mark.parametrize(
    ("day", "action", "elapsed"),
    [
        (1, InactivityAction.KEEP, 0),
        (16, InactivityAction.KEEP, 15),
        (17, InactivityAction.END_CURRENT_RELATION, 16),
    ],
)
def test_document_example(day, action, elapsed):
    result = evaluate_external_inactivity(
        latest_business_date=date(2026, 11, 1),
        observed_at=datetime(2026, 11, day, tzinfo=timezone(timedelta(hours=8))),
        source_read_complete=True,
    )
    assert (result.action, result.elapsed_days) == (action, elapsed)


def test_beijing_midnight_changes_decision():
    for hour, expected in [
        (15, InactivityAction.KEEP),
        (16, InactivityAction.END_CURRENT_RELATION),
    ]:
        result = evaluate_external_inactivity(
            latest_business_date=date(2026, 11, 1),
            observed_at=datetime(2026, 11, 16, hour, tzinfo=UTC),
            source_read_complete=True,
        )
        assert result.action == expected


@pytest.mark.parametrize("latest", [None, date(2026, 1, 1), date(2026, 12, 1)])
def test_incomplete_source_preserves_previous_even_when_record_is_old(latest):
    result = evaluate_external_inactivity(
        latest_business_date=latest,
        observed_at=datetime(2026, 11, 17, tzinfo=UTC),
        source_read_complete=False,
    )
    assert result.action == InactivityAction.PRESERVE_PREVIOUS
    assert result.elapsed_days is None


@pytest.mark.parametrize("latest", [None, date(2026, 12, 1)])
def test_unknown_or_future_business_date_requires_review(latest):
    result = evaluate_external_inactivity(
        latest_business_date=latest,
        observed_at=datetime(2026, 11, 17, tzinfo=UTC),
        source_read_complete=True,
    )
    assert result.action == InactivityAction.REVIEW_REQUIRED


def test_naive_clock_is_rejected():
    with pytest.raises(ValueError, match="时区"):
        evaluate_external_inactivity(
            latest_business_date=date(2026, 11, 1),
            observed_at=datetime(2026, 11, 17),
            source_read_complete=True,
        )


def test_timestamp_cannot_replace_business_date():
    with pytest.raises(ValueError, match="业务日期"):
        evaluate_external_inactivity(
            latest_business_date=datetime(2026, 11, 1, tzinfo=UTC),
            observed_at=datetime(2026, 11, 17, tzinfo=UTC),
            source_read_complete=True,
        )
