from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Event

import httpx
import pytest
from django.db import close_old_connections, connections
from django.utils import timezone

from modules.integration import services
from modules.integration.feishu.project_group_client import FeishuProjectGroupClient
from modules.integration.models import ProjectGroupRequest
from modules.integration.tests import test_project_groups as group_tests
from modules.integration.tests.test_project_groups import (
    approved_request,
)
from modules.integration.use_cases import project_groups

group_fixture = group_tests.group_fixture
subproject_fixture = group_tests.subproject_fixture
review_fixture = group_tests.review_fixture

pytestmark = pytest.mark.django_db(transaction=True)


def threaded(operation):
    close_old_connections()
    try:
        return operation()
    finally:
        connections.close_all()


def test_concurrent_duplicate_event_and_workers_only_post_once(group_fixture, monkeypatch):
    f = group_fixture
    row = approved_request(f)
    barrier = Barrier(2)

    def schedule():
        barrier.wait(timeout=10)
        return services.schedule_project_group_creation(
            row.application_kind, row.application_id, row.approval_round, row.snapshot
        ).pk

    with ThreadPoolExecutor(2) as pool:
        a, b = [pool.submit(threaded, schedule) for _ in range(2)]
        assert a.result(timeout=20) == b.result(timeout=20) == row.pk
    entered, release = Event(), Event()

    def transport(request):
        if request.url.path.endswith("/chats"):
            assert not connections["default"].in_atomic_block
            entered.set()
            assert release.wait(10)
        return f.transport(request)

    monkeypatch.setattr(
        project_groups,
        "group_client",
        lambda: FeishuProjectGroupClient(httpx.MockTransport(transport)),
    )
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(threaded, lambda: services.execute_project_group_creation(row.pk))
        assert entered.wait(10)
        second = pool.submit(threaded, lambda: services.execute_project_group_creation(row.pk))
        assert second.result(timeout=10) == "RUNNING"
        release.set()
        assert first.result(timeout=15) == "SUCCEEDED"
    assert len([r for r in f.calls if r.url.path.endswith("/chats")]) == 1


def test_expired_lease_blocks_late_success_but_preserves_observed_id_for_get_recovery(
    group_fixture, monkeypatch
):
    f = group_fixture
    row = approved_request(f)
    entered, release = Event(), Event()

    def transport(request):
        if request.url.path.endswith("/chats"):
            entered.set()
            assert release.wait(10)
        return f.transport(request)

    monkeypatch.setattr(
        project_groups,
        "group_client",
        lambda: FeishuProjectGroupClient(httpx.MockTransport(transport)),
    )
    with ThreadPoolExecutor(1) as pool:
        worker = pool.submit(threaded, lambda: services.execute_project_group_creation(row.pk))
        assert entered.wait(10)
        ProjectGroupRequest.objects.filter(pk=row.pk).update(
            lease_until=timezone.now() - timedelta(seconds=1)
        )
        assert services.execute_project_group_creation(row.pk) == "UNKNOWN"
        release.set()
        assert worker.result(timeout=15) == "UNKNOWN"
    row.refresh_from_db()
    assert row.chat_id == "oc_test"
    services.reconcile_project_group_results()
    row.refresh_from_db()
    assert row.state == "SUCCEEDED"
    assert len([r for r in f.calls if r.url.path.endswith("/chats")]) == 1
