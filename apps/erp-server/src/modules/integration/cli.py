"""Delegated downloads use existing file owner and purpose authorization."""

from typing import Literal

from ninja import Schema

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli import CliError
from erp_server.command_contracts import OperationSpec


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


def cli_operations():
    return (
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


def cli_download_command(actor, command_id, params):
    if command_id == "file.download":
        return cli_download(actor, params["id"])
    raise CliError("UNKNOWN_COMMAND", 404)


def cli_read(actor, command_id, params):
    raise CliError("STREAM_REQUIRED", 422)
