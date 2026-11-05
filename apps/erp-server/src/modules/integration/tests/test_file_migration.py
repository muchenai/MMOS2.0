"""Synthetic files, real ledger transactions and a strict no-overwrite TOS double."""

import hashlib
import importlib
import os
from contextlib import contextmanager
from datetime import timedelta
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.base import File
from django.db import connection, transaction
from django.utils import timezone

from modules.iam.models import User
from modules.integration.models import FileObject
from modules.integration.storage import TOSStorage
from modules.integration.tests.test_storage import FakeTOSClient

pytestmark = pytest.mark.django_db(transaction=True)


def migration():
    name = "modules.integration.use_cases.file_migration"
    assert importlib.util.find_spec(name), "Migration services must be available"
    return importlib.import_module(name)


@pytest.fixture
def setup(settings, tmp_path, monkeypatch):
    settings.MEDIA_ROOT = tmp_path
    settings.LEGACY_MEDIA_ROOT = ""
    settings.TOS_ENDPOINT = "https://synthetic.example"
    settings.TOS_REGION = "test-region"
    settings.TOS_BUCKET_NAME = "test-bucket"
    settings.TOS_KEY_PREFIX = "test-prefix"
    settings.TOS_CONFIG_VERSION = "v1"
    settings.TOS_ACCESS_KEY = "synthetic"
    settings.TOS_SECRET_KEY = "synthetic"
    client = FakeTOSClient()
    put = client.put_object

    def strict_put(bucket, key, **kwargs):
        assert not connection.in_atomic_block
        assert kwargs["forbid_overwrite"] is True
        if (bucket, key) in client.objects:
            raise FileExistsError("existing")
        return put(bucket, key, **kwargs)

    client.put_object = strict_put
    monkeypatch.setattr(TOSStorage, "client", client)
    actor = User.objects.create(username="migration-admin", is_superuser=True)
    return actor, tmp_path, client


def registered(setup, key="controlled/a.csv", data=b"original"):
    actor, root, _ = setup
    path = root / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return FileObject.objects.create(
        status="READY",
        storage_key=key,
        original_name="a.csv",
        content_type="text/csv",
        size=len(data),
        checksum=hashlib.sha256(data).hexdigest(),
        uploader=actor,
        owner_kind="POSITION_COST_IMPORT",
        owner_reference=str(uuid4()),
        purpose="POSITION_COST_IMPORT_CONTENT",
    )


def test_inventory_registration_and_copy_preserve_identity(setup):
    row = registered(setup)
    actor, root, client = setup
    api = migration()
    result = api.create_file_migration_inventory(actor)
    assert result["counts"] == {"PENDING": 1}, result
    row.refresh_from_db()
    assert row.storage_backend == "LEGACY"
    api.register_local_file_locations(actor, result["batch_id"])
    row.refresh_from_db()
    assert row.storage_backend == "LOCAL"
    result = api.run_file_migration(actor, result["batch_id"])
    row.refresh_from_db()
    assert result["counts"]["SUCCEEDED"] == 1
    assert row.storage_backend == "TOS"
    assert row.storage_key == "controlled/a.csv"
    assert client.objects[("test-bucket", "test-prefix/controlled/a.csv")][0] == b"original"
    assert (root / row.storage_key).read_bytes() == b"original"
    assert FileObject.objects.filter(pk=row.pk).count() == 1


def test_orphans_stable_across_batches_and_unknown_types_blocked(setup):
    actor, root, client = setup
    (root / "orphan.csv").write_bytes(b"orphan")
    (root / "process.log").write_bytes(b"internal log")
    api = migration()
    batches = [api.create_file_migration_inventory(actor) for _ in range(2)]
    for batch in batches:
        api.run_file_migration(actor, batch["batch_id"])
    assert len(client.objects) == 1
    key = next(iter(client.objects))[1]
    assert key.startswith("test-prefix/legacy-unregistered/")
    assert key.endswith(hashlib.sha256(b"orphan").hexdigest() + ".csv")
    assert not FileObject.objects.exists()
    assert api.file_migration_status(actor, batches[0]["batch_id"])["counts"]["BLOCKED"] == 1


@pytest.mark.parametrize("state", ["UPLOAD_RESERVED", "UPLOAD_CLEANUP_PENDING", "UPLOAD_CLEANED"])
def test_reserved_keys_never_become_orphans(setup, state):
    row = registered(setup)
    row.status = state
    row.save()
    actor, _, client = setup
    result = migration().create_file_migration_inventory(actor)
    migration().run_file_migration(actor, result["batch_id"])
    assert client.objects == {}


@pytest.mark.parametrize("state", ["UPLOAD_RESERVED", "UPLOAD_CLEANUP_PENDING", "UPLOAD_CLEANED"])
@pytest.mark.parametrize("business_reference", [False, True])
def test_inventory_accounting_preserves_cleanup_and_real_consumer_protection(
    setup,
    state,
    business_reference,
):
    from modules.annotation.models import Customer, Project, ProjectSigning
    from modules.integration import services
    from modules.integration.models import FileMigrationItem

    actor, root, _client = setup
    token = uuid4().hex
    key, data = f"controlled/{token}.csv", b"unpublished upload"
    path = root / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    expired = (timezone.now() - timedelta(minutes=31)).isoformat()
    row = FileObject.objects.create(
        status=state,
        storage_backend="LOCAL",
        storage_key=key,
        original_name="upload.csv",
        content_type="text/csv",
        size=len(data),
        checksum=hashlib.sha256(data).hexdigest(),
        uploader=actor,
        owner_kind="POSITION_COST_IMPORT",
        owner_reference=str(uuid4()),
        purpose="POSITION_COST_IMPORT_CONTENT",
        details={
            "upload_token": token,
            "upload_expires_at": expired,
            "cleanup_attempts": 0,
            "cleanup_verify_after": expired,
        },
    )
    if business_reference:
        customer = Customer.objects.create(customer_name="Cleanup protection fixture")
        project = Project.objects.create(
            project_code="MIGRATION-CLEANUP-REF",
            project_name="Fixture",
            customer=customer,
        )
        ProjectSigning.objects.create(
            project=project,
            signing_file=row,
            required=True,
            state="HISTORICAL",
        )
    inventory = services.create_file_migration_inventory(actor)
    assert inventory["counts"] == {"EXCLUDED": 1}
    item = FileMigrationItem.objects.get(batch_id=inventory["batch_id"], file_object=row)
    snapshot = item.source_snapshot
    assert item.state == "EXCLUDED" and item.error_code == "registered_nonready"

    result = services.cleanup_unpublished_files()

    assert result == {"deleted": int(not business_reference), "failed": 0}
    row.refresh_from_db()
    item.refresh_from_db()
    assert row.status == ("UPLOAD_PROTECTED" if business_reference else "UPLOAD_CLEANED")
    assert path.exists() is business_reference
    assert row.details["upload_token"] == token
    assert item.file_object_id == row.pk
    assert item.state == "EXCLUDED" and item.source_snapshot == snapshot


def test_inventory_during_upload_does_not_block_failure_cleanup(setup, monkeypatch):
    from modules.integration import services
    from modules.integration.models import FileMigrationItem
    from modules.integration.use_cases import file_uploads
    from modules.payroll import services as payroll

    actor, root, _client = setup
    monkeypatch.setattr(payroll, "position_cost_import_file_access", lambda *a, **kw: None)
    write = file_uploads.save_owned_upload

    def inventoried_write(storage, key, content):
        result = write(storage, key, content)
        assert services.create_file_migration_inventory(actor)["counts"] == {"EXCLUDED": 1}
        User.objects.filter(pk=actor.pk).update(is_active=False)
        return result

    monkeypatch.setattr(file_uploads, "save_owned_upload", inventoried_write)
    with pytest.raises(PermissionDenied):
        services.store_owned_file(
            actor,
            owner_kind="POSITION_COST_IMPORT",
            owner_reference=uuid4(),
            purpose="POSITION_COST_IMPORT_CONTENT",
            data=b"unpublished upload",
            original_name="upload.csv",
            content_type="text/csv",
        )
    row = FileObject.objects.get()
    assert row.status == "UPLOAD_CLEANED"
    assert not (root / row.storage_key).exists()
    assert FileMigrationItem.objects.get(file_object=row).state == "EXCLUDED"


@pytest.mark.parametrize("remote", [b"original", b"conflicting"])
def test_existing_exact_target_verified_without_overwrite(setup, remote):
    row = registered(setup)
    actor, _, client = setup
    client.objects[("test-bucket", "test-prefix/controlled/a.csv")] = (remote, "text/csv")
    api = migration()
    batch = api.create_file_migration_inventory(actor)["batch_id"]
    result = api.run_file_migration(actor, batch)
    row.refresh_from_db()
    assert row.storage_backend == ("TOS" if remote == b"original" else "LEGACY")
    assert client.objects[("test-bucket", "test-prefix/controlled/a.csv")][0] == remote
    assert result["counts"].get("FAILED", 0) == int(remote != b"original")


def test_full_remote_readback_rejects_corruption_and_single_item_retry(setup):
    row = registered(setup)
    actor, _, client = setup
    put = client.put_object

    def corrupt(*args, **kwargs):
        put(*args, **kwargs)
        client.objects[args] = (b"corrupt!", "text/csv")

    client.put_object = corrupt
    api = migration()
    batch = api.create_file_migration_inventory(actor)["batch_id"]
    result = api.run_file_migration(actor, batch)
    row.refresh_from_db()
    assert row.storage_backend == "LEGACY"
    item = result["items"][0]
    client.objects[("test-bucket", "test-prefix/controlled/a.csv")] = (b"original", "text/csv")
    result = api.run_file_migration(actor, batch, item_id=item["id"])
    assert result["counts"]["SUCCEEDED"] == 1


def test_source_changed_after_inventory_leaves_registered_location(setup):
    row = registered(setup)
    actor, root, client = setup
    api = migration()
    batch = api.create_file_migration_inventory(actor)["batch_id"]
    (root / row.storage_key).write_bytes(b"changed!")
    assert api.run_file_migration(actor, batch)["counts"]["FAILED"] == 1
    row.refresh_from_db()
    assert row.storage_backend == "LEGACY"
    assert not client.objects


def test_publication_rechecks_operator_after_upload(setup):
    row = registered(setup)
    actor, _, client = setup
    put = client.put_object

    def revoke(*args, **kwargs):
        put(*args, **kwargs)
        User.objects.filter(pk=actor.pk).update(is_active=False)

    client.put_object = revoke
    api = migration()
    batch = api.create_file_migration_inventory(actor)["batch_id"]
    with pytest.raises(PermissionDenied):
        api.run_file_migration(actor, batch)
    row.refresh_from_db()
    assert row.storage_backend == "LEGACY"
    assert len(client.objects) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"checksum": "0" * 64},
        {"owner_reference": "changed-owner"},
        {"status": "ARCHIVED"},
    ],
)
def test_registered_metadata_changed_after_upload_prevents_publication(setup, change):
    row = registered(setup)
    actor, _, client = setup
    put = client.put_object

    def mutate(*args, **kwargs):
        put(*args, **kwargs)
        FileObject.objects.filter(pk=row.pk).update(**change)

    client.put_object = mutate
    api = migration()
    batch = api.create_file_migration_inventory(actor)["batch_id"]
    result = api.run_file_migration(actor, batch)
    row.refresh_from_db()
    assert row.storage_backend == "LEGACY"
    assert result["items"][0]["error_code"] == "registered_metadata_changed"
    assert len(client.objects) == 1


def test_profile_changes_and_outer_transaction_fail_closed(setup, settings):
    registered(setup)
    actor, _, _ = setup
    api = migration()
    batch = api.create_file_migration_inventory(actor)["batch_id"]
    settings.TOS_BUCKET_NAME = "changed-bucket"
    with pytest.raises(ValueError, match="profile_changed"):
        api.run_file_migration(actor, batch)
    with transaction.atomic(), pytest.raises(ValueError, match="outer_transaction"):
        api.create_file_migration_inventory(actor)


def test_expired_claim_can_resume_without_duplicate_objects(setup):
    registered(setup)
    actor, _, client = setup
    api = migration()
    batch = api.create_file_migration_inventory(actor)["batch_id"]
    from modules.integration.models import FileMigrationItem

    FileMigrationItem.objects.filter(batch_id=batch).update(
        state="COPYING", lease_token=uuid4(), lease_until=timezone.now() - timedelta(seconds=1)
    )
    assert api.run_file_migration(actor, batch)["counts"]["SUCCEEDED"] == 1
    api.run_file_migration(actor, batch)
    assert len(client.objects) == 1


def test_symlink_is_recorded_blocked(setup, tmp_path):
    actor, root, _ = setup
    outside = tmp_path.parent / (tmp_path.name + "-outside.csv")
    outside.write_bytes(b"outside")
    try:
        (root / "link.csv").symlink_to(outside)
    except OSError:
        pytest.skip("Host cannot create symlinks")
    result = migration().create_file_migration_inventory(actor)
    assert result["counts"]["BLOCKED"] == 1


def test_nonadmin_cannot_inventory(setup):
    actor, _, _ = setup
    User.objects.filter(pk=actor.pk).update(is_superuser=False)
    with pytest.raises(PermissionDenied):
        migration().create_file_migration_inventory(actor)


def test_register_local_rechecks_profile_after_hash(setup, settings, monkeypatch, tmp_path):
    row = registered(setup)
    actor, _, _ = setup
    api = migration()
    batch = api.create_file_migration_inventory(actor)["batch_id"]
    original = api._hash

    def change_profile(stream):
        result = original(stream)
        settings.TOS_KEY_PREFIX = "other-prefix"
        return result

    monkeypatch.setattr(api, "_hash", change_profile)
    api.register_local_file_locations(actor, batch)
    row.refresh_from_db()
    assert row.storage_backend == "LEGACY"


def test_incentive_historical_binary_is_registered_without_extension(setup):
    from modules.integration.models import ProjectIncentiveAttachment, ProjectIncentiveSource
    from modules.organization.models import Organization

    actor, root, _ = setup
    source = ProjectIncentiveSource.objects.create(
        company=Organization.objects.create(
            organization_name="Synthetic", organization_type="COMPANY"
        ),
        app_id="synthetic",
        tenant_key="synthetic",
        approval_code="synthetic",
    )
    (root / "incentive-binary").write_bytes(b"historical")
    attachment = ProjectIncentiveAttachment.objects.create(
        source=source,
        generation=1,
        instance_code="synthetic",
        group="rules",
        identity="hash",
        name="synthetic.csv",
        current=False,
        status="READY",
        storage_key="incentive-binary",
        size=10,
        checksum=hashlib.sha256(b"historical").hexdigest(),
    )
    api = migration()
    batch = api.create_file_migration_inventory(actor)["batch_id"]
    api.register_local_file_locations(actor, batch)
    result = api.run_file_migration(actor, batch)
    attachment.refresh_from_db()
    assert attachment.storage_backend == "TOS"
    assert attachment.current is False
    assert result["items"][0]["kind"] == "INCENTIVE_ATTACHMENT"
    assert not FileObject.objects.exists()


def test_stale_worker_cannot_publish_after_lease_replacement(setup):
    from modules.integration.models import FileMigrationItem

    row = registered(setup)
    actor, _, client = setup
    api = migration()
    batch = api.create_file_migration_inventory(actor)["batch_id"]
    put = client.put_object

    def replace_lease(*args, **kwargs):
        put(*args, **kwargs)
        FileMigrationItem.objects.filter(batch_id=batch).update(lease_token=uuid4())

    client.put_object = replace_lease
    result = api.run_file_migration(actor, batch)
    row.refresh_from_db()
    assert row.storage_backend == "LEGACY"
    assert result["counts"] == {"COPYING": 1}


def test_uncertain_commit_keeps_success_and_remote_bytes(setup, monkeypatch):
    row = registered(setup)
    actor, _, client = setup
    api = migration()
    batch = api.create_file_migration_inventory(actor)["batch_id"]
    publish = api._publish

    def uncertain(*args):
        publish(*args)
        raise RuntimeError("commit acknowledgement lost")

    monkeypatch.setattr(api, "_publish", uncertain)
    assert api.run_file_migration(actor, batch)["counts"] == {"SUCCEEDED": 1}
    row.refresh_from_db()
    assert row.storage_backend == "TOS"
    assert len(client.objects) == 1


def test_two_runners_claim_one_item(setup, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from django.db import close_old_connections

    row = registered(setup)
    actor, _, client = setup
    api = migration()
    batch = api.create_file_migration_inventory(actor)["batch_id"]
    copying, release = Event(), Event()
    copy = api._copy

    def slow_copy(*args):
        copying.set()
        assert release.wait(10)
        copy(*args)

    def run():
        close_old_connections()
        try:
            return api.run_file_migration(actor, batch)
        finally:
            close_old_connections()

    monkeypatch.setattr(api, "_copy", slow_copy)
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(run)
        assert copying.wait(10)
        try:
            assert executor.submit(run).result(10)["counts"] == {"COPYING": 1}
        finally:
            release.set()
        assert first.result(10)["counts"] == {"SUCCEEDED": 1}
    row.refresh_from_db()
    assert row.storage_backend == "TOS"
    assert len(client.objects) == 1


def test_cli_uses_authorized_public_services_and_rejects_invalid_actor(setup):
    import io
    import json

    from django.core.management import call_command
    from django.core.management.base import CommandError

    row = registered(setup)
    actor, _, _ = setup
    output = io.StringIO()
    call_command("migrate_business_files", "inventory", "--actor", str(actor.pk), stdout=output)
    batch = json.loads(output.getvalue())["batch_id"]
    call_command(
        "migrate_business_files",
        "run",
        "--actor",
        str(actor.pk),
        "--batch",
        batch,
        stdout=io.StringIO(),
    )
    row.refresh_from_db()
    assert row.storage_backend == "TOS"
    with pytest.raises(CommandError, match="file_migration_permission_denied"):
        call_command("migrate_business_files", "status", "--actor", "999999", "--batch", batch)


@pytest.mark.skipif(os.name != "nt", reason="Windows case-insensitive media paths")
def test_windows_case_alias_of_registered_key_is_not_an_orphan(setup):
    row = registered(setup)
    actor, _, _ = setup
    row.storage_key = row.storage_key.upper()
    row.save()
    result = migration().create_file_migration_inventory(actor)
    assert len(result["items"]) == 1
    assert result["items"][0]["kind"] == "FILE_OBJECT"


def slow_transfer(setup, monkeypatch, phase, *, lose_lease=None):
    from modules.integration.models import FileMigrationItem

    api = migration()
    actor, _, client = setup
    row = registered(setup, data=b"x" * (32 * 1024 * 1024))
    batch = api.create_file_migration_inventory(actor)["batch_id"]
    if phase == "existing_remote":
        client.objects[("test-bucket", "test-prefix/controlled/a.csv")] = (
            b"x" * (32 * 1024 * 1024),
            "text/csv",
        )
    clock = [api.timezone.now()]
    monkeypatch.setattr(api.timezone, "now", lambda: clock[0])
    observed = {"reads_in_transaction": [], "remote_chunks": 0, "replacement_token": None}
    original_open = api._open_source

    class SlowSource(File):
        passes = 0

        def read(self, size=-1):
            if self.tell() == 0:
                self.passes += 1
            chunk = self.file.read(size)
            observed["reads_in_transaction"].append(connection.in_atomic_block)
            if chunk and self.passes == {"local_first": 1, "upload": 2, "local_final": 3}.get(
                phase
            ):
                clock[0] += timedelta(seconds=31)
            return chunk

    @contextmanager
    def open_slow_source(*args):
        with original_open(*args) as stream:
            yield SlowSource(stream)

    monkeypatch.setattr(api, "_open_source", open_slow_source)

    def put_chunks(bucket, key, **kwargs):
        assert kwargs["forbid_overwrite"] is True
        if (bucket, key) in client.objects:
            raise FileExistsError("existing")
        chunks = []
        while chunk := kwargs["content"].read(1024 * 1024):
            chunks.append(chunk)
        client.objects[(bucket, key)] = (b"".join(chunks), kwargs["content_type"])

    client.put_object = put_chunks
    get_object = client.get_object

    def get_slow_object(*args, **kwargs):
        response = get_object(*args, **kwargs)
        read = response.read

        def read_chunk(amount=None):
            chunk = read(amount)
            observed["reads_in_transaction"].append(connection.in_atomic_block)
            if chunk:
                observed["remote_chunks"] += 1
                if phase in {"remote", "existing_remote"}:
                    clock[0] += timedelta(seconds=31)
                if lose_lease and observed["remote_chunks"] == 3:
                    if lose_lease == "replace":
                        token = uuid4()
                        observed["replacement_token"] = token
                        FileMigrationItem.objects.filter(batch_id=batch).update(lease_token=token)
                    elif lose_lease == "expire":
                        FileMigrationItem.objects.filter(batch_id=batch).update(
                            lease_until=clock[0] - timedelta(seconds=1)
                        )
                    else:
                        clock[0] += timedelta(minutes=15)
            return chunk

        response.read = read_chunk
        return response

    client.get_object = get_slow_object
    return row, batch, observed


@pytest.mark.parametrize(
    "phase", ["local_first", "upload", "remote", "existing_remote", "local_final"]
)
def test_progressing_transfer_renews_lease_beyond_original_deadline(setup, monkeypatch, phase):
    from django.test.utils import CaptureQueriesContext

    row, batch, observed = slow_transfer(setup, monkeypatch, phase)
    actor, _, _ = setup
    with CaptureQueriesContext(connection) as queries:
        result = migration().run_file_migration(actor, batch)
    row.refresh_from_db()
    assert row.storage_backend == "TOS", result
    assert result["counts"] == {"SUCCEEDED": 1}
    assert observed["remote_chunks"] == 32
    assert not any(observed["reads_in_transaction"])
    updates = [
        query
        for query in queries
        if query["sql"].startswith("UPDATE") and '"integration_filemigrationitem"' in query["sql"]
    ]
    assert 2 < len(updates) <= 20


@pytest.mark.parametrize("lose_lease", ["replace", "expire", "stall"])
def test_stream_progress_cannot_renew_lost_ownership(setup, monkeypatch, lose_lease):
    from modules.integration.models import FileMigrationItem

    row, batch, observed = slow_transfer(setup, monkeypatch, "remote", lose_lease=lose_lease)
    actor, _, _ = setup
    result = migration().run_file_migration(actor, batch)
    row.refresh_from_db()
    assert row.storage_backend == "LEGACY"
    assert observed["remote_chunks"] < 32
    assert not any(observed["reads_in_transaction"])
    item = FileMigrationItem.objects.get(batch_id=batch)
    if lose_lease == "replace":
        assert item.lease_token == observed["replacement_token"]
        assert result["counts"] == {"COPYING": 1}
    else:
        assert item.state == "FAILED" and item.error_code == "migration_lease_stale"
