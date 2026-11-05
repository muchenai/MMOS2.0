"""Resolve explicit nonsecret file locations; never fall back across backends."""

from django.conf import settings
from django.core.files.base import File
from django.core.files.storage import FileSystemStorage, Storage, default_storage
from django.shortcuts import get_object_or_404

from ..models import FileObject
from ..storage import TOSStorage, validate_storage_key

TOS_LOCATION_KEYS = {"endpoint", "region", "bucket_name", "key_prefix", "config_version"}


def capture_file_storage() -> tuple[str, dict]:
    # Inspect the actual Django write storage, including any configured OPTIONS.
    if isinstance(default_storage, TOSStorage):
        return "TOS", {
            "endpoint": default_storage.endpoint,
            "region": default_storage.region,
            "bucket_name": default_storage.bucket_name,
            "key_prefix": default_storage.key_prefix,
            "config_version": settings.TOS_CONFIG_VERSION,
        }
    if isinstance(default_storage, FileSystemStorage):
        local = FileSystemStorage(location=settings.LEGACY_MEDIA_ROOT or settings.MEDIA_ROOT)
        if default_storage.location != local.location:
            raise ValueError("file_storage_location_invalid")
        return "LOCAL", {}
    raise ValueError("file_storage_backend_unsupported")


def get_file_storage(file_object) -> Storage:
    backend = file_object.storage_backend
    location = file_object.storage_location
    if backend == "LEGACY":
        return default_storage
    if backend == "LOCAL" and location == {}:
        return FileSystemStorage(location=settings.LEGACY_MEDIA_ROOT or settings.MEDIA_ROOT)
    if (
        backend == "TOS"
        and isinstance(location, dict)
        and set(location) == TOS_LOCATION_KEYS
        and all(isinstance(value, str) for value in location.values())
        and all(location[key].strip() for key in ("endpoint", "region", "bucket_name"))
    ):
        if location["key_prefix"]:
            validate_storage_key(location["key_prefix"])
        return TOSStorage(
            endpoint=location["endpoint"],
            region=location["region"],
            bucket_name=location["bucket_name"],
            key_prefix=location["key_prefix"],
            custom_domain="",
        )
    raise ValueError("file_storage_location_invalid")


def file_object_exists(file_id: int) -> bool:
    row = get_object_or_404(FileObject, pk=file_id, status="READY")
    validate_storage_key(row.storage_key)
    return get_file_storage(row).exists(row.storage_key)


def open_file_object(file_id: int) -> File:
    row = get_object_or_404(FileObject, pk=file_id, status="READY")
    validate_storage_key(row.storage_key)
    return get_file_storage(row).open(row.storage_key, "rb")
