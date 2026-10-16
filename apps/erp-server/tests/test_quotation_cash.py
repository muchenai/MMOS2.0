"""Cash attribution depends on when money left, not only the allocation peak."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from modules.annotation.use_cases.quotation_cash import cash_by_receipt

START = datetime(2026, 10, 15, tzinfo=UTC)


def allocation(amount, created, reversed_at=None):
    return {
        "receipt_id": 1,
        "receivable__batch_id": 7,
        "receipt__status": "POSTED",
        "receipt__amount": Decimal("200.00"),
        "amount": Decimal(amount),
        "created_at": START + timedelta(seconds=created),
        "status": "REVERSED" if reversed_at is not None else "POSTED",
        "reversed_at": START + timedelta(seconds=reversed_at) if reversed_at is not None else None,
    }


@pytest.mark.parametrize("outgoing_time,expected", [(4, "150.00"), (9, "100.00")])
def test_outflow_before_later_peak_is_not_subtracted_from_that_peak(outgoing_time, expected):
    # Intentionally unsorted input. The 150 peak survives its reversal to 100.
    allocations = [
        allocation("100.00", 8),
        allocation("150.00", 6, 7),
        allocation("50.00", 3, 5),
        allocation("100.00", 1, 2),
    ]
    outgoing = {
        "receipt_id": 1,
        "adjustment__batch_id": 7,
        "amount": Decimal("50.00"),
        "created_at": START + timedelta(seconds=outgoing_time),
    }
    assert cash_by_receipt(7, allocations, [outgoing]) == {1: Decimal(expected)}


def test_tied_outflows_are_each_subtracted_once_and_foreign_batch_is_excluded():
    outgoing = {
        "receipt_id": 1,
        "adjustment__batch_id": 7,
        "amount": Decimal("20.25"),
        "created_at": START + timedelta(seconds=3),
    }
    assert cash_by_receipt(
        7,
        [allocation("100.00", 1, 2)],
        [outgoing, {**outgoing, "adjustment__batch_id": 8}, outgoing],
    ) == {1: Decimal("59.50")}


@pytest.mark.parametrize("reverse_second", [None, 5])
def test_reversals_after_outflow_do_not_increase_cash(reverse_second):
    outgoing = {
        "receipt_id": 1,
        "adjustment__batch_id": 7,
        "amount": Decimal("50.00"),
        "created_at": START + timedelta(seconds=3),
    }
    assert cash_by_receipt(
        7, [allocation("40.00", 1, 4), allocation("60.00", 2, reverse_second)], [outgoing]
    ) == {1: Decimal("50.00")}


def test_new_allocation_after_partial_reversal_adds_at_most_its_amount():
    outgoing = {
        "receipt_id": 1,
        "adjustment__batch_id": 7,
        "amount": Decimal("50.00"),
        "created_at": START + timedelta(seconds=3),
    }
    assert cash_by_receipt(
        7,
        [allocation("40.00", 1, 4), allocation("60.00", 2), allocation("40.00", 5)],
        [outgoing],
    ) == {1: Decimal("90.00")}


def test_reallocation_without_outflow_reuses_already_attributed_cash():
    assert cash_by_receipt(
        7, [allocation("40.00", 1, 3), allocation("60.00", 2), allocation("40.00", 4)], []
    ) == {1: Decimal("100.00")}
