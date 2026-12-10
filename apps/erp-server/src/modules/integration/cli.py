"""Integration domain CLI dispatcher: controlled files, external sync & Feishu operations."""

from __future__ import annotations

from typing import Literal

from ninja import Schema

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli import CliError
from erp_server.command_contracts import OperationSpec

from . import cli_business, cli_feishu


class FileDownloadInput(StrictSchema):
    id: PositiveId


class FileDownloadOut(Schema):
    """Streaming operation. Use the CLI with --output, or the authenticated stream endpoint."""

    file_id: int


class FileUploadInput(StrictSchema):
    project_id: PositiveId
    purpose: Literal["EVIDENCE", "ACCEPTANCE", "PROFIT", "SIGNING", "INVOICE"]
    file: str


class FileUploadOut(Schema):
    file_id: int
    project_id: int
    original_name: str
    content_type: str
    size: int
    purpose: str


_CORE_SPECS: tuple[OperationSpec, ...] = (
    OperationSpec(
        "file.upload",
        ("file", "upload"),
        "file:write",
        FileUploadInput,
        FileUploadOut,
        "POST /api/v1/assistant/files/upload",
        domain="integration",
        group="file",
        risk="write",
        idempotency_mode="upload_receipt",
        transport="multipart",
        idempotency_key_schema={
            "type": "string",
            "minLength": 1,
            "maxLength": 128,
            "pattern": r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$",
        },
        binary_spec={"file_field": "file", "max_bytes": 20 * 1024 * 1024},
    ),
    OperationSpec(
        "file.download",
        ("file", "download"),
        "file:read",
        FileDownloadInput,
        FileDownloadOut,
        "GET /api/v1/integrations/files/{file_id}/download",
        domain="integration",
        group="file",
        transport="download",
        binary_spec={"max_bytes": 100_000_000},
    ),
)

ALL_SPECS: tuple[OperationSpec, ...] = _CORE_SPECS + cli_business.SPECS + cli_feishu.SPECS


def _owner(command_id: str):
    if command_id in cli_business.COMMAND_IDS:
        return cli_business
    if command_id in cli_feishu.COMMAND_IDS:
        return cli_feishu
    raise CliError("UNKNOWN_COMMAND", 404)


def cli_operations() -> tuple[OperationSpec, ...]:
    return ALL_SPECS


def cli_download(actor, file_id):
    from . import services

    response = services.download_file(actor, file_id)
    length = response.get("Content-Length")
    if length is not None and int(length) > 100_000_000:
        response.close()
        raise CliError("FILE_TOO_LARGE", 422)
    original_stream = response.streaming_content

    def bounded_stream():
        size = 0
        try:
            for chunk in original_stream:
                size += len(chunk)
                if size > 100_000_000:
                    raise CliError("FILE_TOO_LARGE", 422)
                yield chunk
        finally:
            stream = getattr(response, "file_to_stream", None)
            if stream is not None:
                stream.close()

    response.streaming_content = bounded_stream()
    response["Cache-Control"] = "private, no-store"
    return response


def cli_download_command(actor, command_id: str, params: dict):
    if command_id == "file.download":
        return cli_download(actor, params["id"])
    if command_id in cli_business.COMMAND_IDS:
        return cli_business.handle_download(actor, command_id, params)
    raise CliError("UNKNOWN_COMMAND", 404)


def cli_read(actor, command_id: str, params: dict):
    if command_id == "file.download":
        raise CliError("STREAM_REQUIRED", 422)
    return _owner(command_id).handle_read(actor, command_id, params)


def cli_write(actor, command_id: str, params: dict):
    return _owner(command_id).handle_write(actor, command_id, params)


def cli_write_result(actor, command_id: str, reference: dict):
    return _owner(command_id).handle_write_result(actor, command_id, reference)


def cli_sensitive_preview(actor, command_id: str, params: dict, *, lock: bool = False):
    return _owner(command_id).handle_sensitive_preview(actor, command_id, params, lock=lock)


def cli_sensitive_authorize_plan(
    actor, command_id: str, params: dict, bindings: dict, impact: dict
):
    return _owner(command_id).handle_sensitive_authorize_plan(
        actor, command_id, params, bindings, impact
    )


def cli_sensitive_prepare(actor, command_id: str, params: dict):
    return None


def cli_sensitive_execute(actor, command_id: str, params: dict, *, key: str, prepared=None):
    return _owner(command_id).handle_sensitive_execute(
        actor, command_id, params, key=key, prepared=prepared
    )


def cli_sensitive_result(actor, command_id: str, reference: dict):
    return _owner(command_id).handle_sensitive_result(actor, command_id, reference)
