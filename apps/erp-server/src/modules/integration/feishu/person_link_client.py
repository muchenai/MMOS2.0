"""Person-link reads reuse pagination while retaining strictly bounded identity facts."""

from time import monotonic
from urllib.parse import quote

import httpx
from pydantic import ValidationError

from ..person_link_dto import PersonLinkCandidate
from .contact_client import FeishuContactClient, _directory_user
from .oauth_client import CONTACT_URL, TENANT_TOKEN_URL, FeishuError, identifier, object_field


class PersonLinkReadError(FeishuError):
    pass


class FeishuPersonLinkClient(FeishuContactClient):
    MAX_REQUESTS = 1024

    def __init__(self, *, app, tenant_key, transport=None, deadline=None):
        super().__init__(transport, app=app.require_credentials())
        self.tenant_key = tenant_key
        self.deadline = deadline if deadline is not None else monotonic() + 90
        self.request_count = 0

    def _json(self, client, method, url, **kwargs):
        if self.request_count >= self.MAX_REQUESTS or monotonic() >= self.deadline:
            raise PersonLinkReadError("READ_FAILED")
        self.request_count += 1
        body = super()._json(client, method, url, **kwargs)
        if monotonic() >= self.deadline:
            raise PersonLinkReadError("READ_FAILED")
        data = body.get("data", {})
        if isinstance(data, dict):
            rows = data.get("items", [])
            if "user" in data:
                rows = [data["user"]]
            if isinstance(rows, list):
                for row in rows:
                    if (
                        isinstance(row, dict)
                        and row.get("tenant_key", self.tenant_key) != self.tenant_key
                    ):
                        raise PersonLinkReadError("TENANT_MISMATCH")
        return body

    def _candidate(self, row):
        identity = _directory_user(row)
        try:
            return PersonLinkCandidate(
                **identity, app_id=self.app.app_id, tenant_key=self.tenant_key
            ).model_dump()
        except ValidationError:
            raise PersonLinkReadError("IDENTITY_INCOMPLETE") from None

    def directory(self):
        # Existing helper requires complete pagination; compare scope after all I/O.
        users, departments, user_ids = self._directory_users_with_scope()
        with httpx.Client(timeout=20, follow_redirects=False, transport=self.transport) as client:
            token = self._json(
                client,
                "POST",
                TENANT_TOKEN_URL,
                json={"app_id": self.app.app_id, "app_secret": self.app.app_secret},
            )
            scope = self._scope_ids(
                client,
                {"Authorization": f"Bearer {identifier(token, 'tenant_access_token', 4096)}"},
            )
        if set(scope[0]) != set(departments) or set(scope[1]) != set(user_ids):
            raise PersonLinkReadError("READ_FAILED")
        # _directory_user already removes arbitrary fields. Rebuild its strict DTO.
        try:
            return [
                PersonLinkCandidate(
                    **row, app_id=self.app.app_id, tenant_key=self.tenant_key
                ).model_dump()
                for row in users
            ]
        except ValidationError:
            raise PersonLinkReadError("IDENTITY_INCOMPLETE") from None

    def person(self, user_id):
        with httpx.Client(timeout=10, follow_redirects=False, transport=self.transport) as client:
            token = self._json(
                client,
                "POST",
                TENANT_TOKEN_URL,
                json={"app_id": self.app.app_id, "app_secret": self.app.app_secret},
            )
            body = self._json(
                client,
                "GET",
                CONTACT_URL + quote(user_id, safe=""),
                headers={
                    "Authorization": f"Bearer {identifier(token, 'tenant_access_token', 4096)}"
                },
                params={"user_id_type": "user_id"},
            )
            row = object_field(object_field(body, "data"), "user")
            if identifier(row, "user_id") != user_id:
                raise PersonLinkReadError("IDENTITY_CONFLICT")
            return self._candidate(row)
