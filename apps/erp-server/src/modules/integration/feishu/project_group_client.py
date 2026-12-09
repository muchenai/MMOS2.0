"""Bounded official Feishu protocol. No create retry, token cache, or payload logging."""

import re
from urllib.parse import quote

import httpx
from django.views.decorators.debug import sensitive_variables

from .apps import business_app
from .oauth_client import TENANT_TOKEN_URL, FeishuError

CHATS_URL = "https://open.feishu.cn/open-apis/im/v1/chats"


class GroupClientError(Exception):
    def __init__(self, code, *, uncertain=False, retryable=False):
        self.code, self.uncertain, self.retryable = code, uncertain, retryable
        super().__init__(code)


def _identifier(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value))


class FeishuProjectGroupClient:
    def __init__(self, transport=None):
        self.transport = transport

    @sensitive_variables()
    def _json(self, client, method, url, *, creating=False, **kwargs):
        try:
            # Stream imposes an actual response byte bound before JSON parsing.
            with client.stream(method, url, **kwargs) as response:
                if response.status_code >= 500 or response.status_code == 429:
                    raise GroupClientError(
                        "upstream_unavailable", uncertain=creating, retryable=not creating
                    )
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > 1_048_576:
                        raise GroupClientError("upstream_invalid", uncertain=creating)
                    chunks.append(chunk)
                import json

                body = json.loads(b"".join(chunks))
                if not isinstance(body, dict) or type(body.get("code")) is not int:
                    raise GroupClientError("upstream_invalid", uncertain=creating)
                if body["code"] != 0:
                    raise GroupClientError(
                        "upstream_rejected", uncertain=creating and body["code"] == 232068
                    )
                if response.status_code != 200:
                    raise GroupClientError("upstream_invalid", uncertain=creating)
                return body
        except httpx.HTTPError:
            raise GroupClientError(
                "upstream_unavailable", uncertain=creating, retryable=not creating
            ) from None
        except ValueError:
            raise GroupClientError("upstream_invalid", uncertain=creating) from None

    @sensitive_variables()
    def _headers(self, client):
        try:
            app = business_app("project").require_credentials()
        except FeishuError:
            raise GroupClientError("configuration_invalid") from None
        token = self._json(
            client,
            "POST",
            TENANT_TOKEN_URL,
            json={"app_id": app.app_id, "app_secret": app.app_secret},
        ).get("tenant_access_token")
        if not isinstance(token, str) or not token or len(token) > 4096:
            raise GroupClientError("upstream_invalid")
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=utf-8",
        }

    @sensitive_variables()
    def member_statuses(self, open_ids):
        """Read one complete batch; never infer active status from missing users/fields."""
        if not 1 <= len(open_ids) <= 50 or len(set(open_ids)) != len(open_ids):
            raise GroupClientError("member_status_unavailable")
        if not all(_identifier(value) for value in open_ids):
            raise GroupClientError("member_status_unavailable")
        try:
            with httpx.Client(
                timeout=10, follow_redirects=False, transport=self.transport
            ) as client:
                body = self._json(
                    client,
                    "GET",
                    "https://open.feishu.cn/open-apis/contact/v3/users/batch",
                    headers=self._headers(client),
                    params=[("user_id_type", "open_id"), *[("user_ids", oid) for oid in open_ids]],
                )
        except GroupClientError as error:
            raise GroupClientError("member_status_unavailable", retryable=error.retryable) from None
        data = body.get("data")
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise GroupClientError("member_status_unavailable")
        result = {}
        for item in items:
            oid = item.get("open_id") if isinstance(item, dict) else None
            status = item.get("status") if isinstance(item, dict) else None
            if oid not in open_ids or oid in result or not isinstance(status, dict):
                raise GroupClientError("member_status_unavailable")
            if any(type(status.get(key)) is not bool for key in ("is_frozen", "is_resigned")):
                raise GroupClientError("member_status_unavailable")
            result[oid] = {key: status[key] for key in ("is_frozen", "is_resigned")}
        if set(result) != set(open_ids):
            raise GroupClientError("member_status_unavailable")
        return result

    @sensitive_variables()
    def create(self, *, request_id, name, open_ids, owner_open_id, set_bot_manager=False):
        if (
            not isinstance(name, str)
            or not name.strip()
            or not 1 <= len(open_ids) <= 50
            or len(set(open_ids)) != len(open_ids)
            or not all(_identifier(v) for v in open_ids)
            or not _identifier(owner_open_id)
            or owner_open_id not in open_ids
            or type(set_bot_manager) is not bool
            or not re.fullmatch(r"[a-zA-Z0-9-]{1,50}", request_id)
        ):
            raise GroupClientError("invalid_request")
        invite_ids = [oid for oid in open_ids if oid != owner_open_id]
        params = {"user_id_type": "open_id", "uuid": request_id}
        if set_bot_manager:
            params["set_bot_manager"] = "true"
        with httpx.Client(timeout=10, follow_redirects=False, transport=self.transport) as client:
            headers = self._headers(client)
            body = self._json(
                client,
                "POST",
                CHATS_URL,
                creating=True,
                headers=headers,
                params=params,
                json={
                    "name": name,
                    "owner_id": owner_open_id,
                    "user_id_list": invite_ids,
                    "chat_mode": "group",
                    "chat_type": "private",
                    "group_message_type": "chat",
                },
            )
            data = body.get("data")
            chat_id = data.get("chat_id") if isinstance(data, dict) else None
            if not _identifier(chat_id):
                raise GroupClientError("upstream_invalid", uncertain=True)
            return chat_id

    @sensitive_variables()
    def verify(self, *, chat_id, name, open_ids, tenant_key, owner_open_id=None):
        if not _identifier(chat_id) or (
            owner_open_id is not None and not _identifier(owner_open_id)
        ):
            raise GroupClientError("verification_incomplete", uncertain=True)
        url = CHATS_URL + "/" + quote(chat_id, safe="")
        with httpx.Client(timeout=10, follow_redirects=False, transport=self.transport) as client:
            headers = self._headers(client)
            group = self._json(
                client,
                "GET",
                url,
                headers=headers,
                params={"user_id_type": "open_id"},
            ).get("data")
            if (
                not isinstance(group, dict)
                or group.get("name") != name
                or group.get("tenant_key") != tenant_key
                or group.get("chat_type") != "private"
                or group.get("chat_mode") != "group"
                or group.get("external") is not False
                or (
                    owner_open_id is not None
                    and (
                        group.get("owner_id") != owner_open_id
                        or group.get("owner_id_type") not in (None, "open_id")
                    )
                )
            ):
                raise GroupClientError("verification_mismatch", uncertain=True)
            members, seen_tokens, token = set(), set(), ""
            for _ in range(100):
                params = {"member_id_type": "open_id", "page_size": 100}
                if token:
                    params["page_token"] = token
                page = self._json(
                    client, "GET", url + "/members", headers=headers, params=params
                ).get("data")
                if (
                    not isinstance(page, dict)
                    or not isinstance(page.get("items"), list)
                    or type(page.get("has_more")) is not bool
                ):
                    raise GroupClientError("verification_incomplete", uncertain=True)
                for item in page["items"]:
                    if (
                        not isinstance(item, dict)
                        or item.get("member_id_type") != "open_id"
                        or item.get("tenant_key") != tenant_key
                        or not _identifier(item.get("member_id"))
                    ):
                        raise GroupClientError("verification_mismatch", uncertain=True)
                    members.add(item["member_id"])
                if not page["has_more"]:
                    break
                token = page.get("page_token")
                if (
                    not isinstance(token, str)
                    or not token
                    or len(token) > 4096
                    or token in seen_tokens
                ):
                    raise GroupClientError("verification_incomplete", uncertain=True)
                seen_tokens.add(token)
            else:
                raise GroupClientError("verification_incomplete", uncertain=True)
            bot = self._json(client, "GET", url + "/members/is_in_chat", headers=headers).get(
                "data"
            )
            if (
                members != set(open_ids)
                or not isinstance(bot, dict)
                or bot.get("is_in_chat") is not True
            ):
                raise GroupClientError("verification_mismatch", uncertain=True)
            return sorted(members)
