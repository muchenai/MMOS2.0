"""Integration domain CLI dispatcher: controlled files, external sync & Feishu operations."""

from __future__ import annotations

from typing import Literal

from ninja import Schema

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli import CliError, bound_stream_response
from erp_server.command_contracts import OperationSpec

from . import cli_business, cli_feishu
from .dto.cli_files import CLI_PROJECT_FILE_PURPOSES, CliProjectFileId, CliProjectFilePurpose

FILE_DOWNLOAD_MAX_BYTES = 100_000_000


class FileDownloadInput(StrictSchema):
    id: CliProjectFileId
    requirement_id: PositiveId | None = None
    application_id: PositiveId | None = None
    submission_round: PositiveId | None = None
    preview: bool = False


class FileDownloadOut(Schema):
    """Streaming operation. Use the CLI with --output, or the authenticated stream endpoint."""

    file_id: int


class FileUploadInput(StrictSchema):
    project_id: PositiveId | None = None
    purpose: Literal[CliProjectFilePurpose, "REQUIREMENT_ATTACHMENT"]
    file: str


class FileUploadOut(Schema):
    file_id: int
    project_id: int | None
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
        binary_spec={"max_bytes": FILE_DOWNLOAD_MAX_BYTES},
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
    response = cli_download_command(actor, "file.download", {"id": file_id})
    return bound_stream_response(response, max_bytes=FILE_DOWNLOAD_MAX_BYTES)


def cli_download_command(actor, command_id: str, params: dict):
    if command_id == "file.download":
        from . import services

        if params.get("submission_round") and not params.get("application_id"):
            raise CliError("INVALID_PARAMS", 422)
        if params.get("requirement_id") or params.get("application_id"):
            from modules.annotation.services import read_requirement_files

            return read_requirement_files(
                actor,
                params.get("requirement_id"),
                file_id=params["id"],
                application_id=params.get("application_id"),
                submission_round=params.get("submission_round"),
                preview=params.get("preview", False),
            )
        return services.download_file(
            actor, params["id"], allowed_project_purposes=CLI_PROJECT_FILE_PURPOSES
        )
    if command_id in cli_business.COMMAND_IDS:
        return cli_business.handle_download(actor, command_id, params)
    if command_id in cli_feishu.COMMAND_IDS:
        return cli_feishu.handle_download(actor, command_id, params)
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
