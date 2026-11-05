"""Nonsecret storage profiles shared by migration and deployment diagnostics."""

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings

from .storage import validate_storage_key


def profile_digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def legacy_media_root():
    return Path(settings.LEGACY_MEDIA_ROOT or settings.MEDIA_ROOT).absolute()


def migration_target_location():
    location = {
        "endpoint": settings.TOS_ENDPOINT,
        "region": settings.TOS_REGION,
        "bucket_name": settings.TOS_BUCKET_NAME,
        "key_prefix": settings.TOS_KEY_PREFIX,
        "config_version": settings.TOS_CONFIG_VERSION,
    }
    if any(not isinstance(value, str) for value in location.values()) or any(
        not value.strip() for key, value in location.items() if key != "config_version"
    ):
        raise ValueError("file_storage_config_invalid")
    location["key_prefix"] = location["key_prefix"].rstrip("/")
    endpoint = urlsplit(
        location["endpoint"] if "://" in location["endpoint"] else "https://" + location["endpoint"]
    )
    if (
        endpoint.scheme not in {"http", "https"}
        or not endpoint.hostname
        or endpoint.username
        or endpoint.password
        or endpoint.query
        or endpoint.fragment
        or endpoint.path not in {"", "/"}
        or not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", location["bucket_name"])
    ):
        raise ValueError("file_storage_config_invalid")
    try:
        validate_storage_key(location["key_prefix"])
    except Exception:
        raise ValueError("file_storage_config_invalid") from None
    if not settings.TOS_ACCESS_KEY or not settings.TOS_SECRET_KEY:
        raise ValueError("file_storage_credentials_missing")
    return location


def storage_profile_manifest():
    from .use_cases.file_locations import capture_file_storage

    backend, location = capture_file_storage()
    if backend == "TOS":
        configured = migration_target_location()
        if configured != location:
            raise ValueError("file_storage_profile_changed")
    return {
        "storage_backend": backend,
        "storage_config_version": location.get("config_version", ""),
        "storage_profile_fingerprint": profile_digest({"backend": backend, "location": location}),
    }


def check_storage_runtime():
    from .models import FileObject, ProjectIncentiveAttachment
    from .use_cases.file_locations import get_file_storage

    manifest = storage_profile_manifest()
    registries = (
        FileObject.objects.exclude(storage_key__isnull=True).exclude(storage_key=""),
        ProjectIncentiveAttachment.objects.exclude(storage_key=""),
    )
    # Database/schema failures propagate. They must never become a false zero count.
    legacy = sum(query.filter(storage_backend="LEGACY").count() for query in registries)
    local = sum(
        query.filter(storage_backend="LOCAL").exclude(status="UPLOAD_CLEANED").count()
        for query in registries
    )
    if manifest["storage_backend"] == "TOS" and legacy:
        raise ValueError("file_storage_legacy_unresolved")
    try:
        with tempfile.TemporaryFile(dir=settings.FILE_UPLOAD_TEMP_DIR) as scratch:
            scratch.write(b"storage-probe")
            scratch.seek(0)
            if scratch.read() != b"storage-probe":
                raise OSError
    except OSError:
        raise ValueError("file_storage_scratch_unavailable") from None
    try:
        if local and not os.access(legacy_media_root(), os.R_OK):
            raise OSError
        if manifest["storage_backend"] == "LOCAL":
            with tempfile.TemporaryFile(dir=legacy_media_root()) as probe:
                probe.write(b"storage-probe")
                probe.flush()
        for query in registries:
            for row in query.filter(storage_backend="LOCAL", status="READY").iterator():
                with get_file_storage(row).open(row.storage_key, "rb") as stream:
                    stream.read(1)
    except (OSError, ValueError):
        raise ValueError("file_storage_local_unavailable") from None
    return {**manifest, "legacy_files": legacy, "local_files": local, "scratch": "usable"}
