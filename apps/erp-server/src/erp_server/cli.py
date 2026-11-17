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
