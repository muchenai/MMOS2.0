from ninja.security import HttpBearer, SessionAuth


class ErpSessionAuth(SessionAuth):
    def authenticate(self, request, key):
        from .services import current_actor

        if (
            request.path.startswith("/api/v1/iam/cli/")
            and request.headers.get("Authorization")
            and request.user.is_authenticated
        ):
            from erp_server.cli import CliError

            raise CliError("MIXED_AUTH", 400)
        return current_actor(request)


erp_session = ErpSessionAuth()


class CliBearerAuth(HttpBearer):
    def __call__(self, request):
        from erp_server.cli import CliError

        result = super().__call__(request)
        if not result:
            raise CliError("AUTHENTICATION_REQUIRED")
        return result

    def authenticate(self, request, token):
        from .services import cli_authenticate_access

        return cli_authenticate_access(request, token)


cli_bearer = CliBearerAuth()
