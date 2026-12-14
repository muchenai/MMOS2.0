"""Transport contract for the bounded CLI protocol."""

from ninja import Schema


class CliError(Exception):
    def __init__(self, code, status=401, *, hint="Request rejected"):
        self.code, self.status, self.hint = code, status, hint


class CliErrorBody(Schema):
    type: str
    code: str
    retryable: bool
    hint: str


class CliMeta(Schema):
    request_id: str
    contract_version: str


class CliEnvelope[Data](Schema):
    ok: bool
    data: Data | None = None
    command: str | None = None
    error: CliErrorBody | None = None
    meta: CliMeta


CLI_ERRORS = {status: CliEnvelope[dict] for status in (400, 401, 403, 404, 409, 410, 422, 429, 503)}


def envelope(request, data=None, *, command=None, error=None):
    result = {
        "ok": error is None,
        "meta": {"request_id": str(request.request_id), "contract_version": "1"},
    }
    if error:
        result["error"] = {
            "type": "authorization" if error.status in (401, 403) else "request_error",
            "code": error.code,
            "retryable": error.status == 429,
            "hint": error.hint,
        }
    else:
        result["data"] = data
    if command:
        result["command"] = command
    return result


def bound_stream_response(response, *, max_bytes: int):
    length = response.get("Content-Length")
    if length is not None and int(length) > max_bytes:
        response.close()
        raise CliError("FILE_TOO_LARGE", 422)
    if response.streaming:
        chunks = response.streaming_content
        file_stream = getattr(response, "file_to_stream", None)

        def bounded_stream():
            size = 0
            try:
                for chunk in chunks:
                    size += len(chunk)
                    if size > max_bytes:
                        raise CliError("FILE_TOO_LARGE", 422)
                    yield chunk
            finally:
                if file_stream is not None:
                    file_stream.close()

        response.streaming_content = bounded_stream()
    elif len(response.content) > max_bytes:
        response.close()
        raise CliError("FILE_TOO_LARGE", 422)
    response["Cache-Control"] = "private, no-store"
    return response


def is_cli_request(request):
    return request.path.startswith(
        (
            "/api/v1/iam/cli/",
            "/api/v1/assistant/commands",
            "/api/v1/assistant/plans",
            "/api/v1/assistant/files/",
            "/api/v1/assistant/executions/",
        )
    )
