"""Transport contract for the bounded CLI protocol."""

import re
from urllib.parse import urlsplit

from django.conf import settings
from ninja import Schema

DEFAULT_ERROR_HINT = "Request rejected"
MAX_VALIDATION_HINT_LENGTH = 300


def sanitize_validation_hint(message: object, *, default: str = DEFAULT_ERROR_HINT) -> str:
    """Keep explicit 422 business/validation hints single-line, bounded, and stack-free."""
    if message is None:
        return default
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(message)).strip()
    text = re.sub(r"\s{2,}", " ", text)
    if not text or "Traceback (" in text:
        return default
    if len(text) > MAX_VALIDATION_HINT_LENGTH:
        return text[: MAX_VALIDATION_HINT_LENGTH - 3].rstrip() + "..."
    return text


def format_validation_errors(errors, *, default: str = DEFAULT_ERROR_HINT) -> str:
    """Format Pydantic/Ninja field validation errors without echoing raw user input values."""
    if not isinstance(errors, (list, tuple)):
        return default
    wrappers = {"body", "payload", "query", "form", "path", "params"}
    parts: list[str] = []
    seen: set[str] = set()
    for item in errors:
        if not isinstance(item, dict):
            continue
        raw_loc = item.get("loc") or ()
        loc_parts = [str(segment) for segment in raw_loc if str(segment)]
        while len(loc_parts) > 1 and loc_parts[0] in wrappers:
            loc_parts.pop(0)
        field_path = ".".join(loc_parts)
        msg = str(item.get("msg") or "").strip()
        if msg.startswith("Value error, "):
            msg = msg.removeprefix("Value error, ").strip()
        if not msg:
            continue
        entry = f"{field_path}: {msg}" if field_path else msg
        if entry in seen:
            continue
        seen.add(entry)
        parts.append(entry)
        if len(parts) >= 5:
            break
    if not parts:
        return default
    return sanitize_validation_hint("; ".join(parts), default=default)


class CliError(Exception):
    def __init__(self, code, status=401, *, hint=DEFAULT_ERROR_HINT):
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


def _request_scheme(request) -> str:
    if request.is_secure():
        return "https"
    forwarded_proto = (
        request.META.get("HTTP_X_FORWARDED_PROTO", "").split(",", 1)[0].strip().lower()
    )
    if forwarded_proto == "https":
        return "https"
    forwarded_scheme = (
        request.META.get("HTTP_X_FORWARDED_SCHEME", "").split(",", 1)[0].strip().lower()
    )
    if forwarded_scheme == "https":
        return "https"
    forwarded = request.META.get("HTTP_FORWARDED", "")
    if forwarded:
        first_hop = forwarded.split(",", 1)[0]
        for directive in first_hop.split(";"):
            key, _, val = directive.strip().partition("=")
            if key.lower() == "proto" and val.strip().strip('"').lower() == "https":
                return "https"
    return request.scheme


def build_cli_web_url(request, path: str) -> str:
    """Build a full origin URL for CLI web confirmation pages, honoring public/proxy config."""
    normalized_path = path if path.startswith("/") else f"/{path}"
    public_base = (getattr(settings, "MMOS_PUBLIC_BASE_URL", "") or "").strip().rstrip("/")
    if public_base:
        parsed = urlsplit(public_base)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            base_path = parsed.path.rstrip("/")
            return f"{parsed.scheme}://{parsed.netloc}{base_path}{normalized_path}"
    if request is None:
        return normalized_path
    host = request.get_host()
    scheme = _request_scheme(request)
    return f"{scheme}://{host}{normalized_path}"
