"""Person-link reads reuse pagination while retaining strictly bounded identity facts."""

import hashlib
import json
from time import monotonic
from urllib.parse import quote

import httpx
from django.utils import timezone
from pydantic import ValidationError

from ..dto.person_identity_links import PersonLinkCandidate, PersonLinkReadProvenance
from .contact_client import FeishuContactClient, _directory_user
from .oauth_client import CONTACT_URL, TENANT_TOKEN_URL, FeishuError, identifier, object_field


class PersonLinkReadError(FeishuError):
    pass


class PersonLinkBudgetExhausted(PersonLinkReadError):
    """The shared worker deadline ended, rather than a permanent directory defect."""


class FeishuPersonLinkClient(FeishuContactClient):
    MAX_REQUESTS = 1024

    def __init__(self, *, app, tenant_key, transport=None, deadline=None):
        super().__init__(transport, app=app.require_credentials())
        self.tenant_key = tenant_key
        self.deadline = deadline if deadline is not None else monotonic() + 90
        self.request_count = 0
        self.page_count = 0

    def _json(self, client, method, url, **kwargs):
        if monotonic() >= self.deadline:
            raise PersonLinkBudgetExhausted("READ_FAILED")
        if self.request_count >= self.MAX_REQUESTS:
            raise PersonLinkReadError("READ_FAILED")
        self.request_count += 1
        try:
            body = super()._json(client, method, url, **kwargs)
        except FeishuError:
            if monotonic() >= self.deadline:
                raise PersonLinkBudgetExhausted("READ_FAILED") from None
            raise
        if monotonic() >= self.deadline:
            raise PersonLinkBudgetExhausted("READ_FAILED")
        data = body.get("data", {})
        if isinstance(data, dict):
            if type(data.get("has_more")) is bool:
                self.page_count += 1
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

    def _provenance(self, source, scope, *, initial_counts):
        encoded = json.dumps(
            dict(app_id=self.app.app_id, tenant_key=self.tenant_key, source=source, scope=scope),
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        return PersonLinkReadProvenance(
            app_id=self.app.app_id,
            tenant_key=self.tenant_key,
            source=source,
            scope_digest=hashlib.sha256(encoded).hexdigest(),
            pagination_complete=True,
            scope_rechecked=source == "DIRECTORY",
            pages_read=self.page_count - initial_counts[0],
            requests_made=self.request_count - initial_counts[1],
            read_at=timezone.now().isoformat(),
        ).model_dump()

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
        initial_counts = self.page_count, self.request_count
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
            candidates = [
                PersonLinkCandidate(
                    **row, app_id=self.app.app_id, tenant_key=self.tenant_key
                ).model_dump()
                for row in users
            ]
        except ValidationError:
            raise PersonLinkReadError("IDENTITY_INCOMPLETE") from None
        return dict(
            candidates=candidates,
            read_provenance=self._provenance(
                "DIRECTORY",
                dict(department_ids=sorted(set(departments)), user_ids=sorted(set(user_ids))),
                initial_counts=initial_counts,
            ),
        )

    def person(self, user_id):
        initial_counts = self.page_count, self.request_count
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
            return dict(
                candidate=self._candidate(row),
                read_provenance=self._provenance(
                    "USER_ID", dict(user_ids=[user_id]), initial_counts=initial_counts
                ),
            )
