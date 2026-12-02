"""Read a single known candidate without creating or changing any HR facts."""

from hashlib import sha256

from django.utils import timezone

from ..feishu.candidate_reader import CandidateReader, candidate_snapshot
from ..feishu.contract_client import ContractClientError
from .candidate_sync_config import current_candidate_sync_config


def read_candidate_source(source, record_id, *, transport=None):
    try:
        config = current_candidate_sync_config()
        if source != config.source:
            raise ValueError("candidate_configuration_changed")
        reader = CandidateReader(config.table, transport=transport)
        names, _ = reader.verify_candidate_schema(config.fields)
        records = reader.known_records([record_id])
        if not records:
            raise ValueError("candidate_source_record_unavailable")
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
