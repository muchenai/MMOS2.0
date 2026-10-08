from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import close_old_connections, connection, transaction

from modules.annotation.models import AcceptanceNumberSequence
from modules.annotation.use_cases.acceptance_numbering import next_acceptance_number


@pytest.mark.django_db(transaction=True)
def test_first_month_concurrent_number_allocation_is_unique():
    if connection.vendor != "postgresql":
        pytest.skip("Row-lock concurrency requires PostgreSQL")
    ready = Barrier(2)

    def allocate():
        close_old_connections()
        try:
            ready.wait(timeout=10)
            with transaction.atomic():
                return next_acceptance_number()
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as workers:
        numbers = list(workers.map(lambda _: allocate(), range(2)))
    assert len(set(numbers)) == 2
    assert all(len(number) == 10 and number.isdigit() for number in numbers)
    assert sorted(number[-6:] for number in numbers) == ["000001", "000002"]
    assert AcceptanceNumberSequence.objects.get().value == 2
