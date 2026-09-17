from urllib.parse import quote

import httpx
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from modules.integration.feishu.oauth_client import (
    CONTACT_URL,
    FeishuError,
    identifier,
    object_field,
)

TENANT_TOKEN_URL = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"


def detect_user_id_type(user_id: str) -> str:
    if user_id.startswith("ou_"):
        return "open_id"
    if user_id.startswith("on_"):
        return "union_id"
    return "user_id"


class FeishuContactClient:
    def __init__(self, transport=None):
        self.transport = transport

    @sensitive_variables()
    def _json(self, client, method, url, **kwargs):
        try:
            response = client.request(method, url, **kwargs)
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError):
            raise FeishuError("feishu_unavailable") from None
        if not isinstance(body, dict) or body.get("code", 0) != 0 or body.get("error"):
            raise FeishuError("feishu_rejected")
        return body

    @sensitive_variables()
    def fetch_contact(self, user_id: str, user_id_type: str | None = None) -> dict:
        if not isinstance(user_id, str) or not user_id.strip():
            raise FeishuError("identity_incomplete")
        user_id = user_id.strip()
        user_id_type = user_id_type or detect_user_id_type(user_id)
        with httpx.Client(timeout=10, follow_redirects=False, transport=self.transport) as client:
            token = self._json(
                client,
                "POST",
                TENANT_TOKEN_URL,
                json={
                    "app_id": settings.FEISHU_CLIENT_ID,
                    "app_secret": settings.FEISHU_CLIENT_SECRET,
                },
            )
            headers = {"Authorization": f"Bearer {identifier(token, 'tenant_access_token', 4096)}"}
            contact = object_field(
                object_field(
                    self._json(
                        client,
                        "GET",
                        CONTACT_URL + quote(user_id, safe=""),
                        headers=headers,
                        params={"user_id_type": user_id_type},
                    ),
                    "data",
                ),
                "user",
            )
            if identifier(contact, user_id_type) != user_id:
                raise FeishuError("identity_conflict")
            return {
                "user_id": identifier(contact, "user_id", required=False),
                "open_id": identifier(contact, "open_id", required=False),
                "union_id": identifier(contact, "union_id", required=False),
                "employee_no": identifier(contact, "employee_no", 64, required=False),
            }
