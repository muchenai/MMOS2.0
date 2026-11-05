from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import UUID

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import OperationalError, close_old_connections, connection, transaction
from django.utils import timezone
from ninja.errors import HttpError

from modules.integration.models import FileObject
from modules.integration.storage import TOSStorage
from modules.integration.tests.test_storage import FakeTOSClient
from modules.integration.use_cases import controlled_files as files
from modules.payroll import services as payroll

pytestmark = pytest.mark.django_db(transaction=True)
ARCHIVE = "5d180cb0-5af7-4ec8-8550-bb137b9b8167"


@pytest.fixture
def owned(monkeypatch):
    actor = get_user_model().objects.create_user(username="upload-reservation-owner")
    client = FakeTOSClient()
    storage = TOSStorage(
        endpoint="synthetic-endpoint",
        region="synthetic-region",
        bucket_name="synthetic-bucket",
        key_prefix="synthetic-prefix",
    )
    monkeypatch.setattr(TOSStorage, "client", client)
    monkeypatch.setattr(default_storage, "_wrapped", storage)
    monkeypatch.setattr(
        payroll, "position_cost_import_file_access", lambda *a, **kw: None, raising=False
    )
    return actor, client, storage


def store(actor, reference=ARCHIVE, data=b"original bytes", purpose="POSITION_COST_IMPORT_SOURCE"):
    return files.store_owned_file(
        actor,
        owner_kind="POSITION_COST_IMPORT",
        owner_reference=reference,
        purpose=purpose,
        data=data,
        original_name="original.csv",
        content_type="text/csv",
    )


@pytest.mark.parametrize("reference", [UUID(ARCHIVE), ARCHIVE.upper(), "{" + ARCHIVE + "}"])
def test_uuid_owner_is_canonical_for_storage_and_download(owned, monkeypatch, reference):
    actor, _client, _storage = owned
    calls = []
    monkeypatch.setattr(
        payroll, "position_cost_import_file_access", lambda actor, ref, **kw: calls.append(ref)
    )
    row = store(actor, reference)
    assert row.owner_reference == ARCHIVE
    response = files.download_file(actor, row.pk)
    assert b"".join(response.streaming_content) == b"original bytes"
    assert calls and set(calls) == {ARCHIVE}
    response.close()


def test_reservation_is_committed_and_key_fixed_before_upload(owned, monkeypatch):
    actor, _client, _storage = owned
    original = TOSStorage._save
    observed = []

    def write(storage, key, content):
        probe = connection.copy(alias="reservation_visibility_probe")
        try:
            with probe.cursor() as cursor:
                cursor.execute(
                    "SELECT status, storage_key FROM file_object WHERE storage_key=%s", [key]
                )
                observed.append(cursor.fetchone())
        finally:
            probe.close()
        assert len(connection.atomic_blocks) == 0
        assert observed[-1] == ("UPLOAD_RESERVED", key)
        return original(storage, key, content)

    monkeypatch.setattr(files, "_owner", lambda *a, **kw: None)
    monkeypatch.setattr(TOSStorage, "_save", write)
    row = store(actor)
    assert observed == [("UPLOAD_RESERVED", row.storage_key)]


def test_database_disconnect_after_upload_retains_recoverable_reservation(owned, monkeypatch):
    actor, client, _storage = owned
    original = TOSStorage._save
    monkeypatch.setattr(files, "_owner", lambda *a, **kw: None)
    with monkeypatch.context() as outage:

        def unavailable(*a, **kw):
            raise OperationalError("synthetic DB disconnect")

        def write(storage, key, content):
            result = original(storage, key, content)
            outage.setattr(connection, "cursor", unavailable)
            return result

        outage.setattr(TOSStorage, "_save", write)
        with pytest.raises(OperationalError):
            store(actor)
    row = FileObject.objects.get()
    assert row.status == "UPLOAD_RESERVED"
    assert len(client.objects) == 1
    future = timezone.now() + timedelta(minutes=31)
    monkeypatch.setattr(timezone, "now", lambda: future)
    assert files.cleanup_unpublished_files()["deleted"] == 1
    row.refresh_from_db()
    assert row.status == "UPLOAD_CLEANED"
    assert not client.objects


def test_hard_interrupt_retains_reservation_for_stale_recovery(owned, monkeypatch):
    actor, client, _storage = owned
    original = TOSStorage._save
    monkeypatch.setattr(files, "_owner", lambda *a, **kw: None)

    def write(storage, key, content):
        original(storage, key, content)
        raise KeyboardInterrupt("synthetic interrupted worker")

    monkeypatch.setattr(TOSStorage, "_save", write)
    with pytest.raises(KeyboardInterrupt):
        store(actor)
    row = FileObject.objects.get()
    assert row.status == "UPLOAD_RESERVED"
    future = timezone.now() + timedelta(minutes=31)
    monkeypatch.setattr(timezone, "now", lambda: future)
    assert files.cleanup_unpublished_files()["deleted"] == 1
    assert not client.objects
    assert FileObject.objects.filter(pk=row.pk, status="UPLOAD_CLEANED").exists()


def test_late_upload_after_cleanup_keeps_tombstone_and_is_rechecked(owned, monkeypatch):
    actor, client, _storage = owned
    original = TOSStorage._save
    monkeypatch.setattr(files, "_owner", lambda *a, **kw: None)
    clock = [timezone.now()]
    monkeypatch.setattr(timezone, "now", lambda: clock[0])

    def write(storage, key, content):
        clock[0] += timedelta(minutes=31)
        assert files.cleanup_unpublished_files()["deleted"] == 1
        assert FileObject.objects.get(storage_key=key).status == "UPLOAD_CLEANED"
        original(storage, key, content)
        raise KeyboardInterrupt("late upload followed by process death")

    monkeypatch.setattr(TOSStorage, "_save", write)
    with pytest.raises(KeyboardInterrupt):
        store(actor)
    assert client.objects
    assert FileObject.objects.get().status == "UPLOAD_CLEANED"
    clock[0] += timedelta(minutes=31)
    assert files.cleanup_unpublished_files()["deleted"] == 1
    assert not client.objects


def test_uncertain_publication_commit_never_deletes_ready_object(owned, monkeypatch):
    actor, client, _storage = owned
    monkeypatch.setattr(files, "_owner", lambda *a, **kw: None)

    def audit(*args):
        def lost_acknowledgement():
            raise OperationalError("synthetic lost commit acknowledgement")

        transaction.on_commit(lost_acknowledgement)

    monkeypatch.setattr(files, "_audit", audit)
    with pytest.raises(OperationalError):
        store(actor)
    assert FileObject.objects.get().status == "READY"
    assert len(client.objects) == 1
    assert files.cleanup_unpublished_files() == {"deleted": 0, "failed": 0}


def test_outer_transaction_is_rejected_before_upload(owned, monkeypatch):
    actor, client, _storage = owned
    monkeypatch.setattr(files, "_owner", lambda *a, **kw: None)
    with transaction.atomic(), pytest.raises(RuntimeError, match="durable"):
        store(actor)
    assert not FileObject.objects.exists()
    assert not client.objects


@pytest.mark.parametrize("different", [False, True])
@pytest.mark.parametrize("purpose", ["POSITION_COST_IMPORT_SOURCE", "POSITION_COST_IMPORT_CONTENT"])
def test_cost_publication_serializes_same_owner_and_cleans_losing_candidate(
    owned,
    monkeypatch,
    different,
    purpose,
):
    actor, client, _storage = owned
    monkeypatch.setattr(files, "_owner", lambda *a, **kw: None)
    barrier = Barrier(2)
    original = TOSStorage._save

    def write(storage, key, content):
        result = original(storage, key, content)
        barrier.wait(timeout=15)
        return result

    monkeypatch.setattr(TOSStorage, "_save", write)

    def run(data):
        close_old_connections()
        try:
            user = get_user_model().objects.get(pk=actor.pk)
            try:
                return store(user, data=data, purpose=purpose).pk
            except HttpError as exc:
                return exc.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(run, b"original bytes")
        second = pool.submit(run, b"different" if different else b"original bytes")
        results = [first.result(timeout=30), second.result(timeout=30)]
    ready = FileObject.objects.get(status="READY")
    assert results.count(409) == int(different)
    assert ready.pk in results
    if not different:
        assert results == [ready.pk, ready.pk]
    assert len(client.objects) == 1
    assert FileObject.objects.filter(status="UPLOAD_CLEANED").count() == 1


def test_cost_replay_requires_fresh_authorization_and_exact_content(owned, monkeypatch):
    actor, client, _storage = owned
    monkeypatch.setattr(files, "_owner", lambda *a, **kw: None)
    row = store(actor)
    assert store(actor).pk == row.pk
    with pytest.raises(HttpError) as conflict:
        store(actor, data=b"changed")
    assert conflict.value.status_code == 409
    get_user_model().objects.filter(pk=actor.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        store(actor)
    assert len(client.objects) == 1


@pytest.mark.parametrize("reference", ["7", "", "bad-id", "../escape", None])
def test_invalid_uuid_is_rejected_before_owner_hook_or_io(owned, monkeypatch, reference):
    actor, client, _storage = owned
    calls = []
    monkeypatch.setattr(
        payroll, "position_cost_import_file_access", lambda *a, **kw: calls.append(a)
    )
    with pytest.raises(HttpError) as invalid:
        store(actor, reference)
    assert invalid.value.status_code == 422
    assert not calls and not client.objects and not FileObject.objects.exists()


def test_cost_replay_rechecks_owner_permission_before_storage_or_lookup(owned, monkeypatch):
    actor, client, _storage = owned
    original = store(actor)

    def denied(*args, **kwargs):
        raise PermissionDenied("revoked archive access")

    monkeypatch.setattr(payroll, "position_cost_import_file_access", denied)
    with pytest.raises(PermissionDenied):
        store(actor)
    assert FileObject.objects.get().pk == original.pk
    assert len(client.objects) == 1


def test_expired_uploader_cannot_publish_after_successful_write(owned, monkeypatch):
    actor, client, _storage = owned
    original = TOSStorage._save
    now = timezone.now()

    def write(storage, key, content):
        result = original(storage, key, content)
        monkeypatch.setattr(timezone, "now", lambda: now + timedelta(minutes=31))
        return result

    monkeypatch.setattr(TOSStorage, "_save", write)
    with pytest.raises(HttpError) as expired:
        store(actor)
    assert expired.value.status_code == 409
    assert not client.objects
    assert FileObject.objects.get().status == "UPLOAD_CLEANED"


def test_existing_reserved_key_is_never_overwritten_or_deleted(owned, monkeypatch):
    from modules.integration.use_cases import file_uploads

    actor, client, storage = owned
    token = UUID(ARCHIVE)
    key = f"controlled/{token.hex}.csv"
    client.objects[(storage.bucket_name, storage._object_key(key))] = (b"foreign bytes", "text/csv")
    monkeypatch.setattr(file_uploads, "uuid4", lambda: token)
    with pytest.raises(HttpError) as conflict:
        store(actor)
    assert conflict.value.status_code == 409
    assert FileObject.objects.get().status == "UPLOAD_KEY_CONFLICT"
    assert storage.open(key).read() == b"foreign bytes"
    assert files.cleanup_unpublished_files() == {"deleted": 0, "failed": 0}


def test_recovery_protects_any_business_reference_to_nonready_reservation(owned, monkeypatch):
    from modules.annotation.models import Customer, Project, ProjectSigning

    actor, client, _storage = owned
    original = TOSStorage._save

    def write(storage, key, content):
        original(storage, key, content)
        raise KeyboardInterrupt("synthetic interrupted worker")

    monkeypatch.setattr(TOSStorage, "_save", write)
    with pytest.raises(KeyboardInterrupt):
        store(actor)
    row = FileObject.objects.get()
    customer = Customer.objects.create(customer_name="Reservation reference fixture")
    project = Project.objects.create(
        project_code="RESERVATION-REF", project_name="Fixture", customer=customer
    )
    ProjectSigning.objects.create(
        project=project, signing_file=row, required=True, state="HISTORICAL"
    )
    future = timezone.now() + timedelta(minutes=31)
    monkeypatch.setattr(timezone, "now", lambda: future)
    assert files.cleanup_unpublished_files() == {"deleted": 0, "failed": 0}
    assert FileObject.objects.get().status == "UPLOAD_PROTECTED"
    assert len(client.objects) == 1
