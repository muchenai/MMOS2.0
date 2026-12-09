"""Read a single known candidate without creating or changing any HR facts."""

import threading
import time
from hashlib import sha256

from django.utils import timezone

from ..feishu.candidate_reader import CandidateReader, candidate_snapshot
from ..feishu.contract_client import ContractClientError
from .candidate_sync_config import current_candidate_sync_config

_LIVE_READ_TIMEOUT_SECONDS = 6.0
_SCHEMA_CACHE_TTL_SECONDS = 300.0
_SCHEMA_CACHE_LOCK = threading.Lock()
_SCHEMA_CACHE: dict[tuple[str, str, str, str, str, str], tuple[dict[str, str], float]] = {}


def clear_candidate_schema_cache() -> None:
    """Clear cached Feishu candidate field mappings (intended for tests or resets)."""
    with _SCHEMA_CACHE_LOCK:
        _SCHEMA_CACHE.clear()


def _schema_cache_key(config):
    table = config.table
    return (
        str(config.source),
        str(config.digest),
        str(table.get("app_id", "")),
        str(table.get("tenant_key", "")),
        str(table.get("base_id", "")),
        str(table.get("table_id", "")),
    )


def _cached_schema_names(config, reader, *, allow_cache: bool):
    if not allow_cache:
        names, _ = reader.verify_candidate_schema(config.fields)
        return names, False
    key = _schema_cache_key(config)
    now = time.monotonic()
    with _SCHEMA_CACHE_LOCK:
        cached = _SCHEMA_CACHE.get(key)
        if cached and cached[1] > now:
            return dict(cached[0]), True
    names, _ = reader.verify_candidate_schema(config.fields)
    with _SCHEMA_CACHE_LOCK:
        _SCHEMA_CACHE[key] = (dict(names), time.monotonic() + _SCHEMA_CACHE_TTL_SECONDS)
    return names, False


def _evict_schema_cache(config):
    key = _schema_cache_key(config)
    with _SCHEMA_CACHE_LOCK:
        _SCHEMA_CACHE.pop(key, None)


def read_candidate_source(
    source,
    record_id,
    *,
    transport=None,
    timeout=_LIVE_READ_TIMEOUT_SECONDS,
    use_schema_cache=None,
):
    allow_cache = (transport is None) if use_schema_cache is None else bool(use_schema_cache)
    try:
        config = current_candidate_sync_config()
        if source != config.source:
            raise ValueError("candidate_configuration_changed")
        reader = CandidateReader(config.table, transport=transport, timeout=timeout)
        names, from_cache = _cached_schema_names(config, reader, allow_cache=allow_cache)
        try:
            records = reader.known_records([record_id])
            if not records:
                raise ValueError("candidate_source_record_unavailable") from None
            snapshot = candidate_snapshot(records[0], names)
        except ContractClientError:
            if not from_cache:
                raise
            _evict_schema_cache(config)
            names, _ = _cached_schema_names(config, reader, allow_cache=True)
            records = reader.known_records([record_id])
            if not records:
                raise ValueError("candidate_source_record_unavailable") from None
            snapshot = candidate_snapshot(records[0], names)
        if current_candidate_sync_config().digest != config.digest:
            raise ValueError("candidate_configuration_changed")
        return {
            "snapshot": snapshot,
            "mapping_version": config.mapping_version,
            "read_at": timezone.now(),
        }
    except ContractClientError as exc:
        raise ValueError(str(exc).replace("contract_", "candidate_", 1)) from None


def read_candidate_attachment(
    source,
    record_id,
    field,
    key,
    *,
    transport=None,
    max_bytes=100 * 1024 * 1024,
    expected_field_id=None,
):
    if field not in {"resume_attachment", "minor_certificate", "written_test"}:
        raise ValueError("candidate_attachment_unavailable")
    result = read_candidate_source(source, record_id, transport=transport)
    files = result["snapshot"].get(field) or []
    attachment = next(
        (item for item in files if sha256(item["file_token"].encode()).hexdigest() == key), None
    )
    if attachment is None:
        raise ValueError("candidate_attachment_unavailable")
    config = current_candidate_sync_config()
    if config.source != source or (
        expected_field_id and config.fields.get(field) != expected_field_id
    ):
        raise ValueError("candidate_configuration_changed")
    try:
        content = CandidateReader(config.table, transport=transport).download_attachment(
            attachment["file_token"], config.fields[field], record_id, max_bytes=max_bytes
        )
    except ContractClientError as exc:
        raise ValueError(str(exc).replace("contract_", "candidate_", 1)) from None
    if current_candidate_sync_config().digest != config.digest:
        raise ValueError("candidate_configuration_changed")
    return {"content": content, "name": attachment.get("name") or "attachment"}
