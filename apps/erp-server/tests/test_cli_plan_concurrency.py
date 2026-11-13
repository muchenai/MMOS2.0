"""Real PostgreSQL execution contention, using committed isolated fixtures."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.db import close_old_connections
from tests.test_cli_plans import confirm, make_plan

from erp_server.cli import CliError
from modules.assistant.models import CommandExecution, CommandPlan
from modules.assistant.services import execute_plan
from modules.iam.models import CliGrant

pytest_plugins = ["tests.test_cli_auth", "tests.test_cli_writes", "tests.test_cli_plans"]
pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize("same_key", [True, False])
def test_concurrent_execution_is_atomic(client, planned, same_key):
    _, browser, row, _, _ = planned
    plan = make_plan(client, planned)
    assert confirm(browser, plan).status_code == 200
    grant_id = CommandPlan.objects.get(pk=plan["id"]).grant_id
    barrier = Barrier(2)

    def run(index):
        close_old_connections()
        try:
            grant = CliGrant.objects.select_related("actor").get(pk=grant_id)
            request = SimpleNamespace(auth=grant, request_id=uuid4())
            barrier.wait(timeout=10)
            try:
                return execute_plan(request, plan["id"], "same" if same_key else f"key{index}")
            except CliError as error:
                return error.code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, range(2)))
    assert sum(isinstance(result, dict) for result in results) == (2 if same_key else 1), results
    if not same_key:
        assert "PLAN_CONSUMED" in results
    assert CommandExecution.objects.count() == 1
    row.refresh_from_db()
    assert row.status == "OFFLINE" and row.version == 2
    assert (
        CommandPlan.objects.get(pk=plan["id"]).consumed_by_execution_id
        == CommandExecution.objects.get().pk
    )


def test_plan_lock_timeout_reports_unknown(client, planned):
    from threading import Event

    from django.db import transaction

    _, browser, _, headers, _ = planned
    from tests.test_cli_plans import execute

    plan = make_plan(client, planned)
    confirm(browser, plan)
    acquired, release = Event(), Event()

    def hold():
        close_old_connections()
        try:
            with transaction.atomic():
                CommandPlan.objects.select_for_update().get(pk=plan["id"])
                acquired.set()
                assert release.wait(timeout=12)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=1) as pool:
        holder = pool.submit(hold)
        assert acquired.wait(timeout=5)
        try:
            response = execute(client, headers, plan)
            assert response.status_code == 503, response.content
            assert response.json()["error"]["code"] == "EXECUTION_OUTCOME_UNKNOWN"
            assert not CommandExecution.objects.exists()
        finally:
            release.set()
        holder.result(timeout=5)


def test_structure_lock_serializes_new_claim(client, planned):
    from threading import Event

    from django.db import transaction

    from modules.annotation.models import ProjectInitiationRequest
    from modules.organization.services import lock_structure_mutation

    _, browser, row, _, _ = planned
    plan = make_plan(client, planned)
    confirm(browser, plan)
    grant_id = CommandPlan.objects.get(pk=plan["id"]).grant_id
    started = Event()

    def run():
        close_old_connections()
        try:
            request = SimpleNamespace(
                auth=CliGrant.objects.select_related("actor").get(pk=grant_id), request_id=uuid4()
            )
            started.set()
            try:
                return execute_plan(request, plan["id"], "racing-claim")
            except CliError as error:
                return error.code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            lock_structure_mutation()
            pending = pool.submit(run)
            assert started.wait(timeout=5)
            ProjectInitiationRequest.objects.create(requirement=row, status="EDITING")
        assert pending.result(timeout=8) == "PLAN_STALE"
    assert not CommandExecution.objects.exists()
