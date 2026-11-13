import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from tests.test_controlled_files import PNG, upload
from tests.test_controlled_files import local_files as local_files
from tests.test_project_trials import _approved_trial

from modules.integration import services
from modules.integration.models import FileObject

pytest_plugins = ["tests.test_cli_auth"]
pytestmark = pytest.mark.django_db


def test_cli_upload_replay_has_one_file_and_safe_result():
    _, pm, project, _ = _approved_trial()
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    args = dict(
        project_id=project.pk, purpose="EVIDENCE", idempotency_key="same", operation_revision="1"
    )
    first = services.cli_upload_file(actor, upload=SimpleUploadedFile("proof.png", PNG), **args)
    replay = services.cli_upload_file(actor, upload=SimpleUploadedFile("proof.png", PNG), **args)
    assert first == replay
    assert FileObject.objects.count() == 1
    assert "storage_key" not in first
    assert services.cli_upload_result(actor, "same")["result"] == first


def test_unprepared_reference_locks_file_until_transaction_end():
    from django.db import connection, transaction
    from django.test.utils import CaptureQueriesContext

    _, pm, project, _ = _approved_trial()
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    file_id = upload(pm, project.pk).json()["file_id"]
    with transaction.atomic(), CaptureQueriesContext(connection) as queries:
        services.validate_file_reference(actor, file_id, project_id=project.pk, purpose="EVIDENCE")
    assert any("FOR UPDATE" in q["sql"] and "file_object" in q["sql"] for q in queries)


def _cli(actor, project, key="same", name="proof.png", purpose="EVIDENCE"):
    return services.cli_upload_file(
        actor,
        project_id=project.pk,
        purpose=purpose,
        upload=SimpleUploadedFile(name, PNG),
        idempotency_key=key,
        operation_revision="1",
    )


def test_upload_conflict_and_output_forbidden():
    from erp_server.cli import CliError

    _, pm, project, _ = _approved_trial()
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    _cli(actor, project)
    with pytest.raises(CliError) as error:
        _cli(actor, project, name="different.png")
    assert error.value.code == "IDEMPOTENCY_CONFLICT"
    with pytest.raises(CliError):
        _cli(actor, project, key="output", purpose="OUTPUT")


def test_candidate_uses_ready_time_and_confirmed_worker_preserves_tombstone(monkeypatch):
    from datetime import timedelta

    from django.utils import timezone

    from modules.integration.models import CliFileUpload

    _, pm, project, _ = _approved_trial()
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    first = _cli(actor, project)
    receipt = CliFileUpload.objects.get()
    CliFileUpload.objects.filter(pk=receipt.pk).update(
        created_at=timezone.now() - timedelta(days=2)
    )
    services.discover_cli_file_cleanup_candidates()
    assert services.my_cli_file_cleanup_candidates(actor) == []
    CliFileUpload.objects.filter(pk=receipt.pk).update(
        ready_at=timezone.now() - timedelta(hours=25)
    )
    services.discover_cli_file_cleanup_candidates()
    candidates = services.my_cli_file_cleanup_candidates(actor)
    assert candidates[0]["file_id"] == first["file_id"]
    assert FileObject.objects.get().status == "READY"
    monkeypatch.setattr("modules.integration.tasks.execute_cli_file_cleanup.delay", lambda pk: None)
    result = services.confirm_cli_file_cleanup(actor, first["file_id"])
    assert result["status"] == "REQUESTED"
    assert FileObject.objects.get().status == "CLI_DELETE_REQUESTED"
    services.execute_cli_file_cleanup(receipt.pk)
    assert FileObject.objects.get().status == "DELETED"
    assert CliFileUpload.objects.get().status == "DELETED"
    assert services.confirm_cli_file_cleanup(actor, first["file_id"])["status"] == "DELETED"


@pytest.fixture
def http_upload(client, employee, settings):
    from tests.test_cli_auth import pair

    user, browser = employee
    user.is_superuser = True
    user.save()
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    _, _, project, _ = _approved_trial()
    settings.FEISHU_CLIENT_ID = "test-app"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-test"]
    _, tokens = pair(client, browser, ["file:write"])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    response = client.post(
        "/api/v1/assistant/files/upload",
        dict(
            project_id=project.pk,
            purpose="EVIDENCE",
            idempotency_key="http",
            operation_revision="1",
            file=SimpleUploadedFile("proof.png", PNG),
        ),
        **headers,
    )
    assert response.status_code == 200, response.content
    return user, browser, headers, response.json()["data"]


UPLOAD_LOOKUPS = [
    ("/api/v1/assistant/files/uploads/lookup", {}),
    ("/api/v1/assistant/executions/lookup", {"command_id": "file.upload"}),
]


@pytest.mark.parametrize("path,command", UPLOAD_LOOKUPS)
def test_cli_multipart_upload_http(client, http_upload, path, command):
    from tests.test_cli_auth import post

    _, _, headers, uploaded = http_upload
    found = post(client, path, {**command, "idempotency_key": "http"}, **headers)
    assert found.status_code == 200, found.content
    assert found.json()["data"] == {"status": "SUCCEEDED", "result": uploaded}
    assert "storage_key" not in str(found.json())
    assert "access_token" not in str(found.json())
    missing = post(client, path, {**command, "idempotency_key": "missing"}, **headers)
    assert missing.json()["data"] == {"status": "NOT_OBSERVED"}


@pytest.mark.parametrize("path,command", UPLOAD_LOOKUPS)
def test_upload_lookup_rechecks_scope_and_current_permission(client, http_upload, path, command):
    from tests.test_cli_auth import pair, post

    user, browser, headers, _ = http_upload
    _, tokens = pair(client, browser, ["file:read"])
    denied = post(
        client,
        path,
        {**command, "idempotency_key": "http"},
        HTTP_AUTHORIZATION="Bearer " + tokens["access_token"],
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "SCOPE_DENIED"
    user.is_superuser = False
    user.save(update_fields=["is_superuser"])
    revoked = post(client, path, {**command, "idempotency_key": "http"}, **headers)
    assert revoked.status_code == 403, revoked.content


@pytest.mark.parametrize("path,command", UPLOAD_LOOKUPS)
def test_upload_lookup_other_actor_cannot_observe_receipt(
    client, http_upload, settings, path, command
):
    from tests.test_cli_auth import pair, post
    from tests.test_project_review import _actor

    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    other = _actor("OTHER-CLI", admin=True)
    _, tokens = pair(client, other, ["file:write"])
    found = post(
        client,
        path,
        {**command, "idempotency_key": "http"},
        HTTP_AUTHORIZATION="Bearer " + tokens["access_token"],
    )
    assert found.status_code == 200, found.content
    assert found.json()["data"] == {"status": "NOT_OBSERVED"}


@pytest.mark.parametrize("path,command", UPLOAD_LOOKUPS)
def test_upload_lookup_preserves_inflight_status(client, http_upload, path, command):
    from datetime import timedelta

    from django.utils import timezone
    from tests.test_cli_auth import post

    _, _, headers, uploaded = http_upload
    FileObject.objects.filter(pk=uploaded["file_id"]).update(
        status="UPLOAD_RESERVED",
        details={"upload_expires_at": (timezone.now() + timedelta(minutes=10)).isoformat()},
    )
    response = post(client, path, {**command, "idempotency_key": "http"}, **headers)
    assert response.status_code == 200, response.content
    assert response.json()["data"] == {"status": "UPLOADING"}


@pytest.mark.parametrize("command_id", ["file.download", "unknown.command"])
def test_execution_lookup_rejects_read_and_unknown_commands(client, http_upload, command_id):
    from tests.test_cli_auth import post

    _, _, headers, _ = http_upload
    response = post(
        client,
        "/api/v1/assistant/executions/lookup",
        {"command_id": command_id, "idempotency_key": "http"},
        **headers,
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "UNKNOWN_COMMAND"


def _candidate():
    from datetime import timedelta

    from django.utils import timezone

    from modules.integration.models import CliFileUpload

    _, pm, project, _ = _approved_trial()
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    file_id = _cli(actor, project)["file_id"]
    CliFileUpload.objects.update(ready_at=timezone.now() - timedelta(hours=25))
    services.discover_cli_file_cleanup_candidates()
    return actor, pm, project, file_id


def test_session_candidates_require_session_csrf_and_ownership(client):
    actor, browser, _, file_id = _candidate()
    response = browser.get("/api/v1/integrations/cli-files")
    assert response.status_code == 200, response.content
    assert response.json()["items"][0]["file_id"] == file_id
    assert client.get("/api/v1/integrations/cli-files").status_code == 401
    assert (
        browser.post(
            f"/api/v1/integrations/cli-files/{file_id}/confirm",
            HTTP_AUTHORIZATION="Bearer anything",
        ).status_code
        == 403
    )
    browser.enforce_csrf_checks = True
    browser.handler.enforce_csrf_checks = True
    assert browser.post(f"/api/v1/integrations/cli-files/{file_id}/confirm").status_code == 403


@pytest.mark.parametrize("target", ["other-cli", "web", "own-web", "missing"])
def test_session_confirmation_hides_files_outside_personal_cli_receipts(target):
    from tests.test_project_review import _actor

    _, owner, project, file_id = _candidate()
    browser = _actor("NO-PROJECT-ACCESS")
    if target in {"web", "own-web"}:
        file_id = upload(owner, project.pk).json()["file_id"]
        if target == "own-web":
            browser = owner
    elif target == "missing":
        file_id += 100000
    response = browser.post(f"/api/v1/integrations/cli-files/{file_id}/confirm")
    assert response.status_code == 404, response.content


def test_session_confirmation_preserves_owner_permission_revocation():
    actor, browser, _, file_id = _candidate()
    actor.user_permissions.clear()
    response = browser.post(f"/api/v1/integrations/cli-files/{file_id}/confirm")
    assert response.status_code == 403, response.content


def test_session_confirmation_accepts_owner_candidate(monkeypatch):
    _, browser, _, file_id = _candidate()
    monkeypatch.setattr("modules.integration.tasks.execute_cli_file_cleanup.delay", lambda pk: None)
    response = browser.post(f"/api/v1/integrations/cli-files/{file_id}/confirm")
    assert response.status_code == 200, response.content
    assert response.json() == {"file_id": file_id, "status": "REQUESTED"}


def test_cleanup_failure_bounded_and_new_bindings_rejected(monkeypatch):
    from ninja.errors import HttpError

    from modules.integration.models import CliFileUpload
    from modules.integration.use_cases import cli_files

    actor, _, project, file_id = _candidate()
    services.confirm_cli_file_cleanup(actor, file_id)
    with pytest.raises(HttpError):
        services.validate_file_reference(actor, file_id, project_id=project.pk, purpose="EVIDENCE")

    class BrokenStorage:
        def delete(self, key):
            raise OSError("unavailable")

    monkeypatch.setattr(cli_files, "get_file_storage", lambda row: BrokenStorage())
    for _ in range(8):
        services.recover_cli_file_cleanup()
    receipt = CliFileUpload.objects.get()
    assert receipt.status == "DELETE_FAILED"
    assert receipt.attempts == 5
    assert FileObject.objects.get().status == "CLI_DELETE_REQUESTED"


@pytest.mark.django_db(transaction=True)
def test_upload_inflight_same_key_unknown_and_registration_precedes_io(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from django.db import close_old_connections

    from erp_server.cli import CliError
    from modules.integration.models import CliFileUpload
    from modules.integration.use_cases import file_uploads

    _, pm, project, _ = _approved_trial()
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    entered, release = Event(), Event()
    original = file_uploads.save_owned_upload

    def hold(*args):
        assert CliFileUpload.objects.get().file_object.status == "UPLOAD_RESERVED"
        entered.set()
        assert release.wait(10)
        return original(*args)

    monkeypatch.setattr(file_uploads, "save_owned_upload", hold)

    def upload_thread():
        close_old_connections()
        try:
            return _cli(actor, project)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(upload_thread)
        assert entered.wait(10)
        try:
            with pytest.raises(CliError) as error:
                _cli(actor, project)
            assert error.value.code == "EXECUTION_OUTCOME_UNKNOWN"
        finally:
            release.set()
        result = future.result(10)
    assert services.cli_upload_result(actor, "same")["result"] == result
    assert FileObject.objects.count() == 1


def test_confirm_dispatch_failure_is_accepted(django_capture_on_commit_callbacks, monkeypatch):
    actor, _, _, file_id = _candidate()

    def unavailable(pk):
        raise OSError("broker offline")

    monkeypatch.setattr("modules.integration.tasks.execute_cli_file_cleanup.delay", unavailable)
    with django_capture_on_commit_callbacks(execute=True):
        result = services.confirm_cli_file_cleanup(actor, file_id)
    assert result["status"] == "REQUESTED"
    services.recover_cli_file_cleanup()
    assert FileObject.objects.get().status == "DELETED"


def test_bound_candidate_removed_and_confirm_refused():
    from ninja.errors import HttpError

    from modules.annotation.models import AcceptanceBatch

    actor, _, project, file_id = _candidate()
    AcceptanceBatch.objects.create(
        project=project,
        sequence=1,
        title="bound",
        amount=1,
        delivery_scope="",
        recorded_by=actor,
        evidence_file_id=file_id,
    )
    assert services.my_cli_file_cleanup_candidates(actor) == []
    with pytest.raises(HttpError):
        services.confirm_cli_file_cleanup(actor, file_id)
    services.discover_cli_file_cleanup_candidates()
    from modules.integration.models import CliFileUpload

    assert CliFileUpload.objects.get().status == "READY"


def test_prepared_proof_rejected_after_confirmation():
    from ninja.errors import HttpError

    actor, _, project, file_id = _candidate()
    proof = services.prepare_file_reference(
        actor, file_id, project_id=project.pk, purpose="EVIDENCE"
    )
    services.confirm_cli_file_cleanup(actor, file_id)
    with pytest.raises(HttpError):
        services.validate_file_reference(
            actor, file_id, project_id=project.pk, purpose="EVIDENCE", prepared=proof
        )


def test_worker_rechecks_revoked_permission(monkeypatch):
    from modules.integration.models import CliFileUpload

    actor, _, _, file_id = _candidate()
    services.confirm_cli_file_cleanup(actor, file_id)
    actor.is_active = False
    actor.save(update_fields=["is_active"])
    services.recover_cli_file_cleanup()
    assert CliFileUpload.objects.get().error_code == "AUTHORIZATION_REVOKED"
    assert FileObject.objects.get().status == "CLI_DELETE_REQUESTED"


@pytest.mark.django_db(transaction=True)
def test_postgres_binding_wins_before_confirmation():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from django.db import close_old_connections, transaction
    from ninja.errors import HttpError

    from modules.annotation.models import AcceptanceBatch

    actor, _, project, file_id = _candidate()
    bound, release = Event(), Event()

    def bind():
        close_old_connections()
        try:
            with transaction.atomic():
                services.validate_file_reference(
                    actor, file_id, project_id=project.pk, purpose="EVIDENCE"
                )
                AcceptanceBatch.objects.create(
                    project=project,
                    sequence=1,
                    title="bound",
                    amount=1,
                    delivery_scope="",
                    recorded_by=actor,
                    evidence_file_id=file_id,
                )
                bound.set()
                assert release.wait(10)
        finally:
            close_old_connections()

    def confirm():
        close_old_connections()
        try:
            with pytest.raises(HttpError):
                services.confirm_cli_file_cleanup(actor, file_id)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        binding = pool.submit(bind)
        assert bound.wait(10)
        confirmation = pool.submit(confirm)
        release.set()
        binding.result(10)
        confirmation.result(10)
    assert FileObject.objects.get().status == "READY"


@pytest.mark.parametrize("after_publish", [False, True])
def test_publication_failure_recovers_receipt_without_new_file(monkeypatch, after_publish):
    from modules.integration.models import CliFileUpload
    from modules.integration.use_cases import file_uploads

    _, pm, project, _ = _approved_trial()
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    publish = file_uploads._publish

    def fail(*args):
        if after_publish:
            publish(*args)
        raise RuntimeError("response lost")

    monkeypatch.setattr(file_uploads, "_publish", fail)
    with pytest.raises(RuntimeError):
        _cli(actor, project)
    assert CliFileUpload.objects.count() == 1
    result = services.cli_upload_result(actor, "same")
    if after_publish:
        assert result["status"] == "SUCCEEDED"
        assert _cli(actor, project) == result["result"]
    else:
        assert result["status"] == "UPLOAD_CLEANED"
    assert FileObject.objects.count() == 1


def test_replay_survives_new_grant_and_ownership_remains_personal():
    from uuid import uuid4

    from django.http import Http404

    from modules.integration.models import CliFileUpload

    actor, _, project, file_id = _candidate()
    first = services.cli_upload_file(
        actor,
        project_id=project.pk,
        purpose="EVIDENCE",
        upload=SimpleUploadedFile("proof.png", PNG),
        idempotency_key="same",
        operation_revision="1",
        grant_id=uuid4(),
    )
    assert first["file_id"] == file_id
    other = get_user_model().objects.exclude(pk=actor.pk).first()
    assert services.my_cli_file_cleanup_candidates(other) == []
    with pytest.raises(Http404):
        services.confirm_cli_file_cleanup(other, file_id)
    assert CliFileUpload.objects.count() == 1


def test_deletion_crash_retries_same_storage_and_file(monkeypatch):
    from datetime import timedelta

    from django.utils import timezone

    from modules.integration.models import CliFileUpload
    from modules.integration.use_cases import cli_files

    actor, _, _, file_id = _candidate()
    services.confirm_cli_file_cleanup(actor, file_id)
    storage = cli_files.get_file_storage(FileObject.objects.get())
    original = storage.delete
    calls = []

    def crash(key):
        calls.append(key)
        original(key)
        raise KeyboardInterrupt("worker lost")

    monkeypatch.setattr(storage, "delete", crash)
    monkeypatch.setattr(cli_files, "get_file_storage", lambda row: storage)
    with pytest.raises(KeyboardInterrupt):
        services.execute_cli_file_cleanup(CliFileUpload.objects.get().pk)
    assert CliFileUpload.objects.get().status == "DELETING"
    CliFileUpload.objects.update(lease_until=timezone.now() - timedelta(seconds=1))
    monkeypatch.setattr(storage, "delete", lambda key: (calls.append(key), original(key)))
    services.recover_cli_file_cleanup()
    assert CliFileUpload.objects.get().status == "DELETED"
    assert len(calls) == 2 and calls[0] == calls[1]


@pytest.mark.django_db(transaction=True)
def test_postgres_confirmation_wins_before_binding(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from django.db import close_old_connections, transaction
    from ninja.errors import HttpError

    actor, _, project, file_id = _candidate()
    monkeypatch.setattr("modules.integration.tasks.execute_cli_file_cleanup.delay", lambda pk: None)
    confirmed, release = Event(), Event()

    def confirm():
        close_old_connections()
        try:
            with transaction.atomic():
                services.confirm_cli_file_cleanup(actor, file_id)
                confirmed.set()
                assert release.wait(10)
        finally:
            close_old_connections()

    def bind():
        close_old_connections()
        try:
            with transaction.atomic(), pytest.raises(HttpError):
                services.validate_file_reference(
                    actor, file_id, project_id=project.pk, purpose="EVIDENCE"
                )
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        confirmation = pool.submit(confirm)
        assert confirmed.wait(10)
        binding = pool.submit(bind)
        release.set()
        confirmation.result(10)
        binding.result(10)
    assert FileObject.objects.get().status == "CLI_DELETE_REQUESTED"


def test_exhausted_crash_is_observable_failed_state():
    from datetime import timedelta

    from django.utils import timezone

    from modules.integration.models import CliFileUpload

    actor, _, _, file_id = _candidate()
    services.confirm_cli_file_cleanup(actor, file_id)
    CliFileUpload.objects.update(
        status="DELETING", attempts=5, lease_until=timezone.now() - timedelta(seconds=1)
    )
    services.recover_cli_file_cleanup()
    assert CliFileUpload.objects.get().status == "DELETE_FAILED"


def test_candidate_scanning_rotates_past_existing_candidates():
    from datetime import timedelta

    from django.utils import timezone

    from modules.integration.models import CliFileUpload

    _, pm, project, _ = _approved_trial()
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    _cli(actor, project, key="first")
    _cli(actor, project, key="second")
    CliFileUpload.objects.update(ready_at=timezone.now() - timedelta(hours=25))
    services.discover_cli_file_cleanup_candidates(limit=1)
    services.discover_cli_file_cleanup_candidates(limit=1)
    assert CliFileUpload.objects.filter(status="CANDIDATE").count() == 2


def test_recovery_filters_active_lease_before_limit():
    from datetime import timedelta

    from django.utils import timezone

    from modules.integration.models import CliFileUpload

    actor, _, project, file_id = _candidate()
    first = CliFileUpload.objects.get()
    _cli(actor, project, key="second")
    second = CliFileUpload.objects.exclude(pk=first.pk).get()
    CliFileUpload.objects.filter(pk=second.pk).update(ready_at=timezone.now() - timedelta(hours=25))
    services.discover_cli_file_cleanup_candidates()
    services.confirm_cli_file_cleanup(actor, file_id)
    services.confirm_cli_file_cleanup(actor, second.file_object_id)
    CliFileUpload.objects.filter(pk=first.pk).update(
        status="DELETING", lease_until=timezone.now() + timedelta(minutes=10)
    )
    services.recover_cli_file_cleanup(limit=1)
    second.refresh_from_db()
    assert second.status == "DELETED"
