from types import SimpleNamespace

import pytest
from django.core.exceptions import SuspiciousFileOperation
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage, default_storage

from modules.integration.storage import TOSStorage


def locations():
    from modules.integration.use_cases import file_locations

    return file_locations


def test_explicit_local_reads_ignore_default_tos(settings, tmp_path, monkeypatch):
    settings.LEGACY_MEDIA_ROOT = tmp_path
    local = FileSystemStorage(location=tmp_path)
    local.save("controlled/proof.csv", ContentFile(b"original"))
    row = SimpleNamespace(
        storage_backend="LOCAL", storage_location={}, storage_key="controlled/proof.csv"
    )
    monkeypatch.setattr(default_storage, "_wrapped", TOSStorage())
    monkeypatch.setattr(default_storage, "open", lambda *a: pytest.fail("global backend used"))
    with locations().get_file_storage(row).open(row.storage_key) as stream:
        assert stream.read() == b"original"


def test_tos_location_is_frozen_and_contains_no_credentials(settings, monkeypatch):
    from modules.integration.tests.test_storage import FakeTOSClient

    client = FakeTOSClient()
    source = TOSStorage(
        endpoint="old-endpoint",
        region="old-region",
        bucket_name="old-bucket",
        key_prefix="old-prefix",
    )
    source.__dict__["client"] = client
    monkeypatch.setattr(default_storage, "_wrapped", source)
    backend, snapshot = locations().capture_file_storage()
    assert backend == "TOS"
    assert set(snapshot) == {"endpoint", "region", "bucket_name", "key_prefix", "config_version"}
    settings.TOS_BUCKET_NAME = "changed"
    settings.TOS_KEY_PREFIX = "changed"
    source.save("proof.csv", ContentFile(b"original"))
    monkeypatch.setattr(TOSStorage, "client", client)
    row = SimpleNamespace(
        storage_backend=backend, storage_location=snapshot, storage_key="proof.csv"
    )
    resolved = locations().get_file_storage(row)
    with resolved.open(row.storage_key) as stream:
        assert stream.read() == b"original"
    assert resolved.exists("missing.csv") is False


@pytest.mark.parametrize(
    "key", ["../escape", "/absolute", "a/../escape", "C:/secret", "a\\b", "a//b", "a/./b"]
)
def test_tos_rejects_unsafe_keys(key):
    storage = TOSStorage()
    with pytest.raises(SuspiciousFileOperation):
        storage._object_key(key)


def test_explicit_locator_rejects_secret_or_unknown_fields(settings):
    row = SimpleNamespace(storage_backend="TOS", storage_location={"access_key": "secret"})
    with pytest.raises(ValueError, match="file_storage_location_invalid"):
        locations().get_file_storage(row)


def test_legacy_keeps_default_storage():
    row = SimpleNamespace(storage_backend="LEGACY", storage_location={})
    assert locations().get_file_storage(row) is default_storage
