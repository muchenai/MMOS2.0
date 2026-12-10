"""Opt-in CLI/browser acceptance using only a Pytest-owned PostgreSQL database."""

import importlib.util
import json
import os
import shutil
import subprocess
import time
from datetime import timedelta
from pathlib import Path
from threading import Event, Thread

import httpx
import pytest
from django.conf import settings as django_settings
from django.db import close_old_connections
from django.test import Client
from django.utils import timezone
from tests.test_controlled_files import PNG

from granular_helpers import grant_operation
from modules.iam.models import FeishuIdentity

ROOT = Path(__file__).resolve().parents[3]
pytest_plugins = ["tests.test_granular_project_operations"]
pytestmark = pytest.mark.django_db(transaction=True)


def isolated_cli_database():
    database = str(django_settings.DATABASES["default"]["NAME"])
    if not database.startswith("test_mmos_granular_") or os.getenv("E2E_BASE_URL"):
        raise RuntimeError("CLI acceptance requires a Pytest-owned database")
    return database


@pytest.mark.skipif(os.getenv("MMOS_CLI_ACCEPTANCE_E2E") != "1", reason="Explicit CLI tax run only")
def test_cli_acceptance_v2_tax(client, settings, live_server, tmp_path):
    from tests.test_acceptance_v2 import setup_v2
    from tests.test_cli_auth import pair

    isolated_cli_database()
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.MMOS_CLI_INSTANCE_ID = "cli-acceptance-test"
    settings.SESSION_COOKIE_SECURE = False
    _, pm, _, _, payload = setup_v2()
    executable = ROOT / "packages/mmos-cli/dist/main.js"

    environment = {**os.environ, "MMOS_CLI_HOME": str(tmp_path / "cli-home")}

    def cli(*args, data=None, expect_success=True):
        process = subprocess.run(
            ["node", executable, *args],
            input=json.dumps(data) if data is not None else None,
            env=environment,
            capture_output=True,
            encoding="utf-8",
            timeout=35,
        )
        envelope = json.loads(process.stdout)
        assert (process.returncode == 0) == expect_success, envelope.get("error")
        assert envelope["ok"] is expect_success
        return envelope["data"] if expect_success else envelope["error"]

    cli("profile", "add", "tax-test", "--url", live_server.url)
    scopes = ["acceptance:write", "acceptance:submit", "acceptance:read"]
    _, tokens = pair(client, pm, scopes)
    # Pair through IAM and supply the real per-profile encrypted store over private stdin.
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            """
        import {CredentialStore} from './auth/credentials.js';
        let raw = ''; for await (const chunk of process.stdin) raw += chunk;
        const {origin, tokens} = JSON.parse(raw);
        await new CredentialStore(process.env.MMOS_CLI_HOME, 'tax-test', origin)
          .save({origin, instance_id: tokens.instance_id, tokens});
        """,
        ],
        cwd=executable.parent,
        input=json.dumps({"origin": live_server.url, "tokens": tokens}),
        env=environment,
        encoding="utf-8",
        timeout=35,
        check=True,
    )
    created = cli(
        "acceptance",
        "create",
        "--idempotency-key",
        "create",
        "--data",
        "-",
        data={**payload, "tax_basis": "INCLUSIVE", "tax_amount": "5.37"},
    )
    assert (created["workflow_version"], created["tax_basis"], created["tax_amount"]) == (
        2,
        "INCLUSIVE",
        "5.37",
    )
    target = ["--id", str(created["acceptance_id"])]
    patch = ["acceptance", "update", *target, "--version", str(created["version"])]
    rejected = cli(
        *patch,
        "--tax-amount",
        payload["amount"],
        "--idempotency-key",
        "invalid",
        expect_success=False,
    )
    assert rejected["code"] == "INVALID_PARAMS"
    updated = cli(*patch, "--tax-amount", "2.16", "--idempotency-key", "valid")
    assert (updated["tax_basis"], updated["tax_amount"]) == ("INCLUSIVE", "2.16")
    exclusive = cli(
        "acceptance",
        "update",
        *target,
        "--version",
        str(updated["version"]),
        "--tax-basis",
        "EXCLUSIVE",
        "--idempotency-key",
        "exclusive",
    )
    assert (exclusive["tax_basis"], exclusive["tax_amount"]) == ("EXCLUSIVE", None)
    submitted = cli(
        "acceptance",
        "submit",
        *target,
        "--version",
        str(exclusive["version"]),
        "--idempotency-key",
        "submit",
    )
    assert submitted["status"] == "SUBMITTED"
    saved = cli("acceptance", "get", *target)
    assert (saved["status"], saved["tax_basis"], saved["tax_amount"]) == (
        "SUBMITTED",
        "EXCLUSIVE",
        None,
    )


@pytest.mark.skipif(
    os.getenv("MMOS_CLI_BROWSER_E2E") != "1", reason="Explicit CLI browser run only"
)
def test_cli_pair_query_revoke_browser(ctx, settings, live_server, tmp_path, monkeypatch):
    database = isolated_cli_database()
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_SECRET = "synthetic-browser-secret"
    settings.FEISHU_REDIRECT_URI = "https://example.invalid/api/v1/iam/feishu/callback"
    settings.MMOS_CLI_INSTANCE_ID = "cli-browser-test"
    settings.SESSION_COOKIE_SECURE = False
    settings.CSRF_COOKIE_SECURE = False
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path / "files"
    grant_operation(ctx.person, "annotation.create_acceptance", "self")
    for code in ("annotation.view_project", "annotation.view_quotation", "annotation.view_trial"):
        grant_operation(ctx.person, code, "self")
    for code in (
        "annotation.create_requirement",
        "annotation.edit_requirement",
        "annotation.view_all_requirements",
    ):
        grant_operation(ctx.person, code, "all")
    from modules.annotation.models import ProjectRequirement

    plan_requirements = [
        ProjectRequirement.objects.create(
            name=f"<img src=x onerror=alert(1)> {index}",
            business_type="标注",
            customer=ctx.project.customer,
            status="AVAILABLE",
            flow_revision=7,
            is_legacy=False,
        )
        for index in range(2)
    ]
    from tests.test_finance_1030_cash import default_cash_account

    from finance_test_helpers import grant_finance
    from modules.annotation.models import AcceptanceBatch
    from modules.annotation.models.settlement import (
        InvoiceAllocation,
        SettlementInvoice,
        SettlementReceivable,
    )

    grant_finance(ctx.person, "bank", "cash", "invoice", "receipt", "receivable")
    finance_account = default_cash_account()
    for code in (
        "view_cash_journal",
        "create_cash_entry",
        "allocate_cash_entry",
        "manage_cash_journal",
        "view_settlement_invoice",
        "view_settlement_receivable",
        "view_settlement_receipt",
        "create_settlement_receipt",
        "allocate_settlement_receipt",
    ):
        grant_operation(ctx.person, "annotation." + code, "all")
    ctx.project.status = "OPERATING"
    ctx.project.save(update_fields=["status"])
    finance_batch = AcceptanceBatch.objects.create(
        project=ctx.project,
        sequence=99,
        title="CLI finance",
        amount=10,
        delivery_scope="finance",
        status="ACCEPTED",
        recorded_by=ctx.actor,
    )
    finance_invoice = SettlementInvoice.objects.create(
        project=ctx.project,
        actor=ctx.actor,
        invoice_no="CLI-BROWSER-FINANCE",
        issued_on=timezone.localdate(),
        amount=10,
        idempotency_key="browser-invoice",
        request_hash="test",
    )
    finance_line = InvoiceAllocation.objects.create(
        invoice=finance_invoice, batch=finance_batch, amount=10
    )
    finance_debt = SettlementReceivable.objects.create(
        project=ctx.project,
        batch=finance_batch,
        invoice_allocation=finance_line,
        amount=10,
    )
    loss_marker = tmp_path / "lose-execution-response"
    from erp_server.middleware import RequestIdMiddleware

    original_response = RequestIdMiddleware.__call__

    def truncate_execution_response(middleware, request):
        response = original_response(middleware, request)
        if request.path.endswith("/execute") and loss_marker.exists():
            loss_marker.unlink()
            response.content = b'{"ok":true,"data":'
        return response

    monkeypatch.setattr(RequestIdMiddleware, "__call__", truncate_execution_response)
    browser = Client()
    browser.force_login(ctx.actor)
    session = browser.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    other_browser = Client()
    other_browser.force_login(ctx.other)
    other_session = other_browser.session
    other_session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.other).pk
    other_session["iam_auth_version"] = ctx.other.auth_version
    other_session.save()
    upload_path = tmp_path / "验收截图.png"
    upload_path.write_bytes(PNG)
    prepare_marker = tmp_path / "prepare-files"
    ready_marker = tmp_path / "files-ready"
    stop = Event()
    preparation_errors = []

    def prepare_files():
        close_old_connections()
        try:
            while not stop.wait(0.05):
                if not prepare_marker.exists():
                    continue
                from modules.annotation.models import AcceptanceBatch
                from modules.integration import services
                from modules.integration.models import CliFileUpload

                CliFileUpload.objects.filter(actor=ctx.actor).update(
                    ready_at=timezone.now() - timedelta(hours=25)
                )
                bound = CliFileUpload.objects.get(idempotency_key="browser-file-bound")
                AcceptanceBatch.objects.create(
                    project=ctx.project,
                    sequence=1,
                    title="bound",
                    amount=1,
                    delivery_scope="",
                    recorded_by=ctx.actor,
                    evidence_file=bound.file_object,
                )
                services.discover_cli_file_cleanup_candidates()
                ready_marker.write_text("ready", encoding="utf-8")
                return
        except Exception as error:
            preparation_errors.append(error)
        finally:
            close_old_connections()

    from modules.integration import tasks
    from modules.integration.use_cases import cli_files

    storage_for = cli_files.get_file_storage

    class FailingDeleteStorage:
        def delete(self, name):
            raise OSError("synthetic storage deletion failure")

    monkeypatch.setattr(
        cli_files,
        "get_file_storage",
        lambda row: (
            FailingDeleteStorage()
            if row.original_name == "delete-failure.png"
            else storage_for(row)
        ),
    )
    # Exercise the real task/service synchronously at the queue boundary.
    monkeypatch.setattr(tasks.execute_cli_file_cleanup, "delay", tasks.execute_cli_file_cleanup.run)
    preparation = Thread(target=prepare_files, daemon=True)
    preparation.start()
    spec = importlib.util.spec_from_file_location(
        "cli_e2e_helpers", ROOT / "tests/e2e/run-project-e2e.py"
    )
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    port, _ = helpers.local_ports()
    origin = f"http://127.0.0.1:{port}"
    settings.CSRF_TRUSTED_ORIGINS = [origin]
    pnpm = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
    assert pnpm, "pnpm is required"
    fixtures = tmp_path / "cli-session.json"
    helpers.write_private_json(
        fixtures,
        {
            "finance_receivable_id": finance_debt.pk,
            "finance_bank_account_id": finance_account.pk,
            "finance_date": timezone.localdate().isoformat(),
            "plan_requirement_ids": [row.pk for row in plan_requirements],
            "loss_marker": str(loss_marker),
            "project_id": ctx.project.pk,
            "upload_path": str(upload_path),
            "prepare_marker": str(prepare_marker),
            "ready_marker": str(ready_marker),
            "other_session": other_session.session_key,
            "storage": {
                "cookies": [
                    dict(
                        name=settings.SESSION_COOKIE_NAME,
                        value=session.session_key,
                        domain="127.0.0.1",
                        path="/",
                        expires=-1,
                        httpOnly=True,
                        secure=False,
                        sameSite="Lax",
                    )
                ]
            },
        },
    )
    environment = {
        **os.environ,
        "ERP_API_PROXY": live_server.url.replace("localhost", "127.0.0.1"),
        "MMOS_CLI_E2E_ORIGIN": origin,
        "MMOS_CLI_E2E_DATABASE": database,
        "MMOS_CLI_E2E_FIXTURES": str(fixtures),
        "MMOS_CLI_HOME": str(tmp_path / "cli-home"),
    }
    frontend = None
    try:
        with (tmp_path / "vite.log").open("w", encoding="utf-8") as log:
            frontend = subprocess.Popen(
                [
                    pnpm,
                    "--filter",
                    "@mmos/web-admin",
                    "dev",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--strictPort",
                ],
                cwd=ROOT,
                env=environment,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                if frontend.poll() is not None:
                    raise RuntimeError("Isolated Vite exited")
                try:
                    if httpx.get(origin, timeout=1).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError("Isolated Vite startup timed out")
            result = subprocess.run(
                [
                    pnpm,
                    "--filter",
                    "@mmos/e2e",
                    "exec",
                    "playwright",
                    "test",
                    "--config",
                    "playwright.cli.config.ts",
                ],
                cwd=ROOT,
                env=environment,
                timeout=240,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            print((result.stdout + result.stderr).replace(session.session_key, "[redacted]"))
            assert result.returncode == 0, "CLI browser acceptance failed"
            assert not preparation_errors, preparation_errors
            for row in plan_requirements:
                row.refresh_from_db()
            assert plan_requirements[0].status == "OFFLINE"
            assert plan_requirements[1].status == "AVAILABLE"
            from modules.assistant.models import CommandExecution

            assert (
                CommandExecution.objects.filter(
                    actor=ctx.actor, command_id="requirement.unpublish"
                ).count()
                == 1
            )
            from modules.integration.models import CliFileUpload

            success = CliFileUpload.objects.get(idempotency_key="browser-file-success")
            failure = CliFileUpload.objects.get(idempotency_key="browser-file-failure")
            bound = CliFileUpload.objects.get(idempotency_key="browser-file-bound")
            assert success.status == "DELETED"
            assert not storage_for(success.file_object).exists(success.file_object.storage_key)
            assert failure.status == "DELETE_FAILED"
            assert storage_for(failure.file_object).exists(failure.file_object.storage_key)
            assert bound.file_object.status == "READY"
            assert storage_for(bound.file_object).exists(bound.file_object.storage_key)
    finally:
        stop.set()
        preparation.join(timeout=10)
        fixtures.unlink(missing_ok=True)
        if frontend and frontend.poll() is None:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(frontend.pid), "/T", "/F"],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            else:
                frontend.terminate()
            frontend.wait(timeout=20)
