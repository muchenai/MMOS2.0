"""队列网络请求不能持业务锁；队列故障可有限重投但不是导入成功。"""

import pytest
from django.db import connection

from modules.hr.models import Person
from modules.integration import services, tasks
from modules.integration.models import DirectoryImportConfirmation
from test_directory_confirmation import confirm
from test_directory_confirmation import ready as confirmation_fixture  # noqa: F401
from test_directory_preview import preview_roster as preview_fixture  # noqa: F401
from test_directory_resolution import decision_roster as decision_fixture  # noqa: F401
from test_sync_queries import sync_roster as query_roster  # noqa: F401

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def ready(request):
    return request.getfixturevalue("confirmation_fixture")


def test_broker_request_runs_after_receipt_transaction_commit(ready, monkeypatch):
    r = ready
    states = []

    def broker(batch_id):
        states.append(connection.in_atomic_block)

    monkeypatch.setattr(tasks.execute_directory_import_task, "delay", broker)
    confirm(r)
    assert states == [False]
    assert DirectoryImportConfirmation.objects.get(batch=r.batch).enqueue_attempts == 1


def test_queue_failure_retains_confirmation_and_bounded_recovery(ready, monkeypatch):
    from datetime import timedelta

    from django.utils import timezone

    r = ready

    def unavailable(batch_id):
        raise RuntimeError("private broker credentials")

    monkeypatch.setattr(tasks.execute_directory_import_task, "delay", unavailable)
    confirm(r)
    r.batch.refresh_from_db()
    assert r.batch.status == "CONFIRMED" and r.batch.error_code == "queue_unavailable"
    for _ in range(6):
        DirectoryImportConfirmation.objects.filter(batch=r.batch).update(
            updated_at=timezone.now() - timedelta(minutes=10)
        )
        services.recover_directory_imports()
    receipt = DirectoryImportConfirmation.objects.get(batch=r.batch)
    assert receipt.enqueue_attempts == 4
    assert not Person.objects.filter(employee_no="NEW-01").exists()
    r.batch.refresh_from_db()
    assert r.batch.status == "CONFIRMED"
    assert r.config.authority_mode == "INITIALIZING"
