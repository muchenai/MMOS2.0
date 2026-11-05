"""File-consumer readiness is independent of project-observer credentials."""

import pytest

from modules.integration import storage_profiles
from modules.integration.models import FileObject

pytestmark = pytest.mark.django_db


def test_tos_only_runtime_needs_scratch_not_media(settings, tmp_path):
    settings.TOS_ENDPOINT = "https://synthetic.example"
    settings.TOS_REGION = "test-region"
    settings.TOS_BUCKET_NAME = "test-bucket"
    settings.TOS_KEY_PREFIX = "test-prefix"
    settings.TOS_CONFIG_VERSION = "v1"
    settings.TOS_ACCESS_KEY = settings.TOS_SECRET_KEY = "synthetic"
    settings.STORAGES = {"default": {"BACKEND": "modules.integration.storage.TOSStorage"}}
    settings.MEDIA_ROOT = tmp_path / "absent-media"
    settings.LEGACY_MEDIA_ROOT = ""
    settings.FILE_UPLOAD_TEMP_DIR = str(tmp_path)
    settings.FEISHU_PROJECT_APP_ID = settings.FEISHU_PROJECT_APP_SECRET = ""
    assert hasattr(storage_profiles, "check_storage_runtime"), (
        "Storage-specific readiness is required"
    )
    result = storage_profiles.check_storage_runtime()
    assert result["storage_backend"] == "TOS"
    assert result["scratch"] == "usable"
    assert not settings.MEDIA_ROOT.exists()
    assert "synthetic" not in str(result)
    FileObject.objects.create(storage_key="old.csv", status="ACTIVE")
    with pytest.raises(ValueError, match="legacy_unresolved"):
        storage_profiles.check_storage_runtime()


def test_storage_manifest_detects_destination_changes(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    settings.LEGACY_MEDIA_ROOT = ""
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    assert hasattr(storage_profiles, "check_storage_runtime"), (
        "Storage-specific readiness is required"
    )
    settings.FILE_UPLOAD_TEMP_DIR = str(tmp_path / "absent-scratch")
    with pytest.raises(ValueError, match="scratch_unavailable"):
        storage_profiles.check_storage_runtime()


def test_missing_schema_is_not_reported_as_no_files(settings, tmp_path, monkeypatch):
    from django.db import ProgrammingError
    from django.db.models.query import QuerySet

    settings.MEDIA_ROOT = tmp_path
    settings.LEGACY_MEDIA_ROOT = ""
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}

    def missing_table(self):
        raise ProgrammingError("synthetic missing schema")

    monkeypatch.setattr(QuerySet, "count", missing_table)
    with pytest.raises(ProgrammingError):
        storage_profiles.check_storage_runtime()


def test_pending_local_reservation_keeps_media_dependency_until_cleaned(settings, tmp_path):
    settings.TOS_ENDPOINT = "https://synthetic.example"
    settings.TOS_REGION = "test-region"
    settings.TOS_BUCKET_NAME = "test-bucket"
    settings.TOS_KEY_PREFIX = "test-prefix"
    settings.TOS_CONFIG_VERSION = "v1"
    settings.TOS_ACCESS_KEY = settings.TOS_SECRET_KEY = "synthetic"
    settings.STORAGES = {"default": {"BACKEND": "modules.integration.storage.TOSStorage"}}
    settings.MEDIA_ROOT = tmp_path / "absent-media"
    settings.LEGACY_MEDIA_ROOT = ""
    settings.FILE_UPLOAD_TEMP_DIR = str(tmp_path)
    row = FileObject.objects.create(
        storage_key="reserved.csv", status="UPLOAD_RESERVED", storage_backend="LOCAL"
    )
    with pytest.raises(ValueError, match="local_unavailable"):
        storage_profiles.check_storage_runtime()
    row.status = "UPLOAD_CLEANED"
    row.save()
    assert storage_profiles.check_storage_runtime()["local_files"] == 0
