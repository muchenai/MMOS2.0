from ninja.security import SessionAuth

from .services import current_actor


class ErpSessionAuth(SessionAuth):
    def authenticate(self, request, key):
        return current_actor(request)


erp_session = ErpSessionAuth()
