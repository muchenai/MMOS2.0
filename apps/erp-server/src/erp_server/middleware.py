import json
from uuid import uuid4

from django.contrib.auth.models import AnonymousUser
from django.http import JsonResponse

from erp_server.cli import CliError, envelope, is_cli_request
from modules.iam.services import current_actor, read_scope

READ_METHODS = frozenset({"GET", "HEAD"})
NUL_ERROR_DETAIL = "请求参数不能包含空字符（NUL）"


def contains_nul(value) -> bool:
    """Iteratively detect U+0000 in nested JSON/text structures without recursion risks."""
    stack = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, str):
            if "\x00" in current:
                return True
        elif isinstance(current, dict):
            for key, item in current.items():
                if isinstance(key, str) and "\x00" in key:
                    return True
                stack.append(item)
        elif isinstance(current, (list, tuple)):
            stack.extend(current)
    return False


def _content_media_type(request) -> str:
    return (request.content_type or "").split(";", 1)[0].strip().lower()


def _querydict_has_nul(querydict) -> bool:
    for key, values in querydict.lists():
        if "\x00" in key or any("\x00" in value for value in values):
            return True
    return False


def _request_has_nul(request) -> bool:
    if "\x00" in (request.path_info or "") or "\x00" in request.META.get("QUERY_STRING", ""):
        return True
    if _querydict_has_nul(request.GET):
        return True
    media_type = _content_media_type(request)
    if media_type == "application/json" or media_type.endswith("+json"):
        raw_body = request.body
        if not raw_body:
            return False
        if b"\x00" in raw_body:
            return True
        if b"\\u0000" in raw_body:
            try:
                parsed = json.loads(raw_body)
            except (ValueError, UnicodeDecodeError, RecursionError):
                return False
            return contains_nul(parsed)
        return False
    if media_type == "application/x-www-form-urlencoded":
        return _querydict_has_nul(request.POST)
    # Explicitly leave multipart/form-data and binary upload streams untouched.
    return False


class NullByteRejectionMiddleware:
    """Reject U+0000 in query strings and JSON/urlencoded text inputs before ORM/psycopg."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if _request_has_nul(request):
            if is_cli_request(request):
                if not hasattr(request, "request_id"):
                    request.request_id = uuid4()
                return JsonResponse(
                    envelope(request, error=CliError("INVALID_PARAMS", 400, hint=NUL_ERROR_DETAIL)),
                    status=400,
                )
            return JsonResponse({"detail": NUL_ERROR_DETAIL}, status=400)
        return self.get_response(request)


class RequestIdMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # 不信任外部传入的身份或审计 request-id。
        from modules.audit.services import audit_request, record_rejected_request

        request.request_id = uuid4()
        with audit_request(request):
            response = self.get_response(request)
            if response.status_code in {403, 409, 422} and request.path.startswith(
                ("/api/v1/annotation-projects/", "/api/v1/approvals/", "/api/v1/audit/operations")
            ):
                record_rejected_request(request, response.status_code)
        response["X-Request-ID"] = str(request.request_id)
        if request.path.startswith("/api/"):
            from django.utils.cache import patch_cache_control

            patch_cache_control(response, no_store=True)
        return response


class ReadRequestScopeMiddleware:
    """Share authorization reads across one GET/HEAD API request.

    Writes never get a request-wide scope. If a read request writes anyway, the
    scope drops its cached reads at that statement (see iam.read_scope).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method not in READ_METHODS or not request.path.startswith("/api/"):
            return self.get_response(request)
        with read_scope():
            return self.get_response(request)


class AdminSessionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if (
            request.path.startswith("/admin/")
            and request.user.is_authenticated
            and current_actor(request) is None
        ):
            request.user = AnonymousUser()
        return self.get_response(request)
