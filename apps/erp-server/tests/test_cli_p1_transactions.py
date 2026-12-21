"""通过真实 CLI 路由验证跨事务的产出来源发布、原件归档和确认导入。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections, connection
from django.test import Client
from django.utils import timezone
from tests.test_cli_auth import pair, post
from tests.test_position_cost_import_files import CONTENT, bytes_for
from tests.test_position_cost_import_files import actor as actor

from erp_server.cli import CliError
from modules.annotation.models import ProjectFlowCommand, ProjectOutputConfigurationEvent
from modules.annotation.tests.conftest import output_fixture as output_fixture
from modules.annotation.tests.test_unified_output_source import startup
from modules.assistant.models import CommandExecution, CommandPlan
from modules.audit.models import BusinessOperation
from modules.iam.models import FeishuIdentity
from modules.integration import services as integration
from modules.integration.models import FileObject
from modules.integration.use_cases import file_uploads
from modules.payroll import services as payroll
from modules.payroll.models import (
    PositionCostChange,
    PositionCostImportArchive,
    PositionCostVersion,
)

pytestmark = pytest.mark.django_db(transaction=True)
BASE = "/api/v1/assistant"
OUTPUT = "output.config.save"
DOCUMENTS = "project.startup.submit-documents"
UPLOAD = "payroll.position-cost.import.upload"
IMPORT = "payroll.position-cost.import"
URL = "https://tenant.feishu.cn/sheets/doc1?sheet=tab1"


def cli_session(client, actor, settings, scopes, *, confirm_high_risk=True):
    settings.MMOS_CLI_INSTANCE_ID = "test-p1-transactions"
    browser = Client()
    browser.force_login(actor)
    session = browser.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    _, tokens = pair(client, browser, scopes, confirm_high_risk=confirm_high_risk)
    return browser, {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}


def data(response):
    assert response.status_code == 200, response.content
    return response.json()["data"]


def rejected(response, code):
    assert response.status_code >= 400, response.content
    assert response.json()["error"]["code"] == code, response.content


def invoke(client, headers, command, params, key):
    return post(
        client,
        f"{BASE}/commands/{command}/invoke",
        {"params": params, "operation_revision": "1", "idempotency_key": key},
        **headers,
    )


def lookup(client, headers, command, key):
    return data(
        post(
            client,
            f"{BASE}/executions/lookup",
            {"command_id": command, "idempotency_key": key},
            **headers,
        )
    )


def upload(client, headers, content=CONTENT, name="成本.csv"):
    return client.post(
        f"{BASE}/commands/{UPLOAD}/upload",
        {
            "params_json": "{}",
            "operation_revision": "1",
            "idempotency_key": "original",
            "file": SimpleUploadedFile(name, content.encode(), content_type="text/csv"),
        },
        **headers,
    )


def make_plan(client, headers, actor, content=CONTENT, **extra):
    preview = payroll.import_position_costs(actor, content=content, **extra)
    params = {"content": content, "apply": True, "preview_digest": preview["digest"], **extra}
    plan = data(
        post(
            client,
            f"{BASE}/plans",
            {"command_id": IMPORT, "operation_revision": "1", "params": params},
            **headers,
        )
    )
    return plan["id"], params


def execute(client, headers, plan_id, key="apply"):
    return post(client, f"{BASE}/plans/{plan_id}/execute", {"idempotency_key": key}, **headers)


def interrupt_receipt(monkeypatch):
    save = CommandExecution.save

    def interrupt(self, *args, **kwargs):
        if "result_reference" in (kwargs.get("update_fields") or ()):
            raise CliError("EXECUTION_OUTCOME_UNKNOWN", 503)
        return save(self, *args, **kwargs)

    monkeypatch.setattr(CommandExecution, "save", interrupt)


@pytest.mark.parametrize("command", [OUTPUT, DOCUMENTS])
def test_source_failure_receipt_interruption_and_replay(
    client, settings, output_fixture, monkeypatch, command
):
    f = startup(output_fixture) if command == DOCUMENTS else output_fixture
    _, headers = cli_session(client, f.actor, settings, ["output:write", "project:write"])
    key = "documents" if command == DOCUMENTS else "config"
    source = {"version": 0, "table_url": URL, "sync_effective_from": "2026-07-01"}
    params = {"project_id": f.project.pk, **source}
    if command == DOCUMENTS:
        params = {
            "project_id": f.project.pk,
            "version": f.project.version,
            "idempotency_key": key,
            "management_url": "https://example.com/management",
            "output": source,
        }
        monkeypatch.setattr(
            "modules.annotation.tasks.advance_project_startup_task.delay", lambda pk: None
        )
    reads = []
    read = integration.read_project_table_source

    def inspect(*args, **kwargs):
        assert not connection.in_atomic_block
        reads.append(1)
        if len(reads) == 1:
            raise integration.ProjectTableSourceError("empty_output_file")
        return read(*args, **kwargs)

    monkeypatch.setattr(integration, "read_project_table_source", inspect)
    failed = invoke(client, headers, command, params, key)
    assert failed.status_code == 422, failed.content
    assert lookup(client, headers, command, key)["status"] == "PENDING"
    assert (
        BusinessOperation.objects.filter(action="project.output_source_validation_failed").count()
        == 1
    )
    assert not ProjectOutputConfigurationEvent.objects.exists()
    rejected(invoke(client, headers, command, params | {"version": 7}, key), "IDEMPOTENCY_CONFLICT")

    with monkeypatch.context() as scoped:
        interrupt_receipt(scoped)
        rejected(invoke(client, headers, command, params, key), "EXECUTION_OUTCOME_UNKNOWN")
    assert lookup(client, headers, command, key)["status"] == "PENDING"
    assert ProjectOutputConfigurationEvent.objects.count() == int(command == DOCUMENTS)
    first = data(invoke(client, headers, command, params, key))
    previous_reads = len(reads)
    assert data(invoke(client, headers, command, params, key)) == first
    assert lookup(client, headers, command, key)["result"] == first
    assert len(reads) == previous_reads == (2 if command == DOCUMENTS else 3)
    assert ProjectOutputConfigurationEvent.objects.get().source_version == 1
    if command == DOCUMENTS:
        assert first["links"]["OUTPUT"]["validated"]
        assert first["management_document_url"] == params["management_url"]
        assert ProjectFlowCommand.objects.filter(operation="STARTUP_DOCUMENTS").count() == 1
    else:
        assert first["version"] == 1


def test_upload_recovers_storage_and_missing_receipt(client, settings, actor, monkeypatch):
    _, headers = cli_session(client, actor, settings, ["payroll:position-cost:write"])
    save = file_uploads.save_owned_upload
    writes = []

    def store(*args):
        assert not connection.in_atomic_block
        writes.append(1)
        if len(writes) == 1:
            raise OSError("测试归档中断")
        return save(*args)

    monkeypatch.setattr(file_uploads, "save_owned_upload", store)
    failed = upload(client, headers)
    assert failed.status_code == 503, failed.content
    assert lookup(client, headers, UPLOAD, "original")["status"] == "PENDING"
    source = PositionCostImportArchive.objects.get()
    assert source.original_file_id is None
    rejected(upload(client, headers, CONTENT + "\n"), "IDEMPOTENCY_CONFLICT")
    rejected(upload(client, headers, name="another.csv"), "IDEMPOTENCY_CONFLICT")
    with monkeypatch.context() as scoped:
        interrupt_receipt(scoped)
        rejected(upload(client, headers), "EXECUTION_OUTCOME_UNKNOWN")
    source.refresh_from_db()
    assert bytes_for(source.original_file_id) == CONTENT.encode()
    assert lookup(client, headers, UPLOAD, "original")["status"] == "PENDING"
    first = data(upload(client, headers))
    assert first["archive_id"] == str(source.pk)
    assert first["original_file_id"] == source.original_file_id
    assert (
        data(upload(client, headers))
        == lookup(client, headers, UPLOAD, "original")["result"]
        == first
    )
    assert (
        PositionCostImportArchive.objects.count()
        == FileObject.objects.filter(status="READY").count()
        == 1
    )
    assert len(writes) == 2


def test_confirmed_apply_recovers_and_consumes_once(client, settings, actor, monkeypatch):
    browser, headers = cli_session(
        client, actor, settings, ["payroll:position-cost:write"], confirm_high_risk=False
    )
    source = data(upload(client, headers))
    plan_id, params = make_plan(client, headers, actor, archive_id=source["archive_id"])
    other_plan, _ = make_plan(
        client, headers, actor, CONTENT + "\n", archive_id=source["archive_id"]
    )
    rejected(invoke(client, headers, IMPORT, params, "apply"), "CONFIRMATION_REQUIRED")
    rejected(execute(client, headers, plan_id), "PLAN_NOT_CONFIRMED")
    assert lookup(client, headers, IMPORT, "apply")["status"] == "NOT_OBSERVED"
    assert PositionCostImportArchive.objects.count() == 1
    data(post(browser, f"{BASE}/plans/{plan_id}/confirmation", {}))
    save = file_uploads.save_owned_upload
    writes = []

    def store(*args):
        assert not connection.in_atomic_block
        writes.append(1)
        if len(writes) == 1:
            raise OSError("测试提交件中断")
        return save(*args)

    monkeypatch.setattr(file_uploads, "save_owned_upload", store)
    failed = execute(client, headers, plan_id)
    assert failed.status_code == 503, failed.content
    rejected(execute(client, headers, other_plan), "IDEMPOTENCY_CONFLICT")
    with monkeypatch.context() as scoped:
        interrupt_receipt(scoped)
        rejected(execute(client, headers, plan_id), "EXECUTION_OUTCOME_UNKNOWN")
    assert PositionCostImportArchive.objects.filter(status="STORED").count() == 1
    assert not PositionCostChange.objects.exists() and not PositionCostVersion.objects.exists()
    assert lookup(client, headers, IMPORT, "apply")["status"] == "PENDING"
    assert CommandPlan.objects.get(pk=plan_id).consumed_at is None
    first = data(execute(client, headers, plan_id))
    assert not first["preview"] and first["created_count"] == 1
    assert first["original_file_id"] == source["original_file_id"]
    assert bytes_for(first["submitted_file_id"]) == CONTENT.encode()
    assert (
        CommandPlan.objects.get(pk=plan_id).consumed_by_execution_id
        == CommandExecution.objects.get(command_id=IMPORT).pk
    )
    rejected(execute(client, headers, plan_id, "another"), "PLAN_CONSUMED")
    CommandPlan.objects.filter(pk=plan_id).update(expires_at=timezone.now() - timedelta(seconds=1))
    assert (
        data(execute(client, headers, plan_id))
        == lookup(client, headers, IMPORT, "apply")["result"]
        == first
    )
    assert (
        PositionCostImportArchive.objects.count()
        == FileObject.objects.filter(status="READY").count()
        == 2
    )
    assert PositionCostVersion.objects.count() == PositionCostChange.objects.count() == 1
    assert len(writes) == 2


def test_preview_only_never_archives_or_applies(client, settings, actor, monkeypatch):
    browser, headers = cli_session(client, actor, settings, ["payroll:position-cost:write"])
    monkeypatch.setattr(
        integration, "store_owned_file", lambda *a, **kw: pytest.fail("纯预览不能归档")
    )
    plan = data(
        post(
            client,
            f"{BASE}/plans",
            {"command_id": IMPORT, "operation_revision": "1", "params": {"content": CONTENT}},
            **headers,
        )
    )
    data(post(browser, f"{BASE}/plans/{plan['id']}/confirmation", {}))
    first = data(execute(client, headers, plan["id"], "preview"))
    assert first["preview"] and first["archive_id"] is None
    assert data(execute(client, headers, plan["id"], "preview")) == first
    assert (
        not PositionCostImportArchive.objects.exists() and not PositionCostVersion.objects.exists()
    )


@pytest.mark.parametrize("expire", [False, True])
def test_import_serializes_keys_and_rechecks_plan_after_storage(
    client, settings, actor, monkeypatch, expire
):
    browser, headers = cli_session(client, actor, settings, ["payroll:position-cost:write"])
    plan_id, _ = make_plan(client, headers, actor)
    data(post(browser, f"{BASE}/plans/{plan_id}/confirmation", {}))
    entered, release = Event(), Event()
    save = file_uploads.save_owned_upload
    writes = []

    def store(*args):
        assert not connection.in_atomic_block
        writes.append(1)
        entered.set()
        assert release.wait(timeout=30)
        return save(*args)

    def run():
        close_old_connections()
        try:
            return execute(Client(), headers, plan_id)
        finally:
            close_old_connections()

    monkeypatch.setattr(file_uploads, "save_owned_upload", store)
    with ThreadPoolExecutor(max_workers=1) as pool:
        worker = pool.submit(run)
        try:
            assert entered.wait(timeout=30)
            rejected(execute(client, headers, plan_id), "EXECUTION_OUTCOME_UNKNOWN")
            rejected(execute(client, headers, plan_id, "second-key"), "EXECUTION_OUTCOME_UNKNOWN")
            assert lookup(client, headers, IMPORT, "apply")["status"] == "PENDING"
            if expire:
                CommandPlan.objects.filter(pk=plan_id).update(
                    expires_at=timezone.now() - timedelta(seconds=1)
                )
        finally:
            release.set()
        response = worker.result(timeout=30)
    if expire:
        rejected(response, "PLAN_EXPIRED")
        assert CommandPlan.objects.get(pk=plan_id).consumed_at is None
        assert not PositionCostChange.objects.exists() and not PositionCostVersion.objects.exists()
        assert lookup(client, headers, IMPORT, "apply")["status"] == "PENDING"
    else:
        assert data(response)["created_count"] == 1
        assert data(execute(client, headers, plan_id)) == data(response)
        assert PositionCostChange.objects.count() == 1
    assert len(writes) == 1
