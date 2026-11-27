from uuid import uuid4

from django.contrib.auth.models import AnonymousUser

from modules.iam.services import current_actor, read_scope

READ_METHODS = frozenset({"GET", "HEAD"})


class RequestIdMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # 不信任外部传入的身份或审计 request-id。
        request.request_id = uuid4()
        response = self.get_response(request)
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
