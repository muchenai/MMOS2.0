"""Delegated downloads use existing file owner and purpose authorization."""

from ninja import Schema

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli import CliError
from erp_server.command_contracts import OperationSpec


class FileDownloadInput(StrictSchema):
    id: PositiveId


class FileDownloadOut(Schema):
    """Streaming operation. Use the CLI with --output, or the authenticated stream endpoint."""

    file_id: int


def cli_operations():
    return (
        OperationSpec(
            "file.download",
            ("file", "download"),
            "file:read",
            FileDownloadInput,
            FileDownloadOut,
            "GET /api/v1/integrations/files/{file_id}/download",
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


def cli_read(actor, command_id, params):
    raise CliError("STREAM_REQUIRED", 422)
